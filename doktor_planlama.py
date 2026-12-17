"""
Doktorların aylık rutin kontrol planı ve günlük rotaları (kısıtlar belgesi K27).

Kurallar (kullanıcı kararı, 17.12.2026):
  - Doktorlar hemşire ekiplerinden AYRI araçla, kendi rotalarıyla çıkar.
  - Her aktif hasta her takvim ayında bir kez rutin kontrolden geçer; bir kontrol 20 dk.
  - Acil doktor ziyaretleri planlanamaz; bu plana girmez.

Yöntem (iki adım):
  1. Ay planı: Ayın bu ay henüz görülmemiş hastaları doğu-batı sırasına (boylam) dizilip, bir doktorun bir günde
     görebileceği en fazla hasta sayısına göre komşu gruplara bölünür (Trabzon kıyı boyunca uzandığı için yakın
     hastalar aynı güne düşer). Gruplar ayın iş günlerine eşit aralıklarla ve doktorlara sırayla dağıtılır.
  2. Günlük rota: Her grup için tek araçlı rota, hemşire rotalarıyla aynı model ve yol ağıyla (optimizasyon.rota_coz)
     kan alımı olmadan çözülür. 3 haftalık trafik yoğunluğu verisi varsa yolculuklar saatine göre zamanlanır.
     Öğle arası kuralı aynıdır. Doktor ekipman teslim etmediği için merkeze dönüşte ek süre yoktur.

Bir hastanın o ayki kontrolü, doktorun o hasta için muayene notu kaydetmesiyle "yapıldı" sayılır.
"""

import calendar
import datetime as dt
import math
from dataclasses import dataclass, field

import pandas as pd

import ayarlar
import optimizasyon
import planlama
import trafik_profili
import veritabani
import veri_yukle

ISLEM = "Doktor rutin kontrolü"


@dataclass
class DoktorGunu:
    tarih: dt.date
    doktor_id: int
    doktor: str
    rota: optimizasyon.EkipRotasi
    atlanan: list = field(default_factory=list)
    trafik_kaynagi: str | None = None

    @property
    def mesai_asimi_dk(self) -> int:
        return max(0, self.rota.bitis_dk - ayarlar.dakika(ayarlar.DOKTOR_MESAI_BITIS))


def doktorlar() -> pd.DataFrame:
    return veritabani.tablo("SELECT id, ad_soyad FROM kullanicilar WHERE rol = 'doktor' AND aktif = 1 ORDER BY id")


def ay_sinirlari(yil: int, ay: int) -> tuple[dt.date, dt.date]:
    return dt.date(yil, ay, 1), dt.date(yil, ay, calendar.monthrange(yil, ay)[1])


def is_gunleri(yil: int, ay: int, baslangic: dt.date) -> list[dt.date]:
    """Ayın, baslangic'tan itibaren doktorların çıktığı günleri (varsayılan: hafta içi)."""
    ilk, son = ay_sinirlari(yil, ay)
    gun = max(ilk, baslangic)
    sonuc = []
    while gun <= son:
        if (ayarlar.GUNLER[gun.weekday()] in ayarlar.DOKTOR_IS_GUNLERI
                and (gun.month, gun.day) not in ayarlar.RESMI_TATILLER):
            sonuc.append(gun)
        gun += dt.timedelta(days=1)
    return sonuc


def bu_ay_gorulenler(yil: int, ay: int) -> set[str]:
    """Bu takvim ayında muayene notu kaydedilmiş (kontrolü yapılmış) hastalar."""
    ilk, son = ay_sinirlari(yil, ay)
    t = veritabani.tablo("SELECT DISTINCT hasta_kodu FROM doktor_notlari WHERE tarih BETWEEN ? AND ?",
                         (ilk.isoformat(), son.isoformat()))
    return set(t["hasta_kodu"])


def planlanacak_hastalar(yil: int, ay: int) -> pd.DataFrame:
    """Bu ay henüz görülmemiş, konumu bilinen aktif hastalar."""
    h = veri_yukle.hastalari_yukle()
    h = h[h["aktif"] & h["enlem"].notna()]
    return h[~h["hasta_kodu"].isin(bu_ay_gorulenler(yil, ay))].reset_index(drop=True)


def _gruplar(h: pd.DataFrame, grup_sayisi: int) -> list[pd.DataFrame]:
    """Doğu-batı sırasına göre komşu, olabildiğince eşit büyüklükte gruplar."""
    sirali = h.sort_values("boylam").reset_index(drop=True)
    boyut, kalan = divmod(len(sirali), grup_sayisi)
    gruplar, i = [], 0
    for g in range(grup_sayisi):
        n = boyut + (1 if g < kalan else 0)
        gruplar.append(sirali.iloc[i:i + n])
        i += n
    return [g for g in gruplar if len(g)]


def gun_rotasi(hastalar: pd.DataFrame, tarih: dt.date, doktor: str, sure_limiti_sn: int = 2):
    """Bir doktorun bir gündeki rotası: (EkipRotasi, atlanan, trafik_kaynagi)."""
    merkez, lab = planlama.sabit_noktalar()
    z = pd.DataFrame({"hasta_kodu": hastalar["hasta_kodu"].values, "enlem": hastalar["enlem"].values,
                      "boylam": hastalar["boylam"].values, "sure_dk": ayarlar.DOKTOR_ZIYARET_DK,
                      "kan_alimi": False, "islemler": ISLEM})
    gun = ayarlar.GUNLER[tarih.weekday()]
    profil, kaynak = None, "Trafiği hesaba katmadan"
    if trafik_profili.var_mi("3_hafta"):
        profil, kaynak = trafik_profili.gun_profili("3_hafta", gun), trafik_profili.aciklama("3_hafta")
    s = optimizasyon.rota_coz(z, merkez, lab, ekip_sayisi=1, ekip_adlari=[doktor], sure_limiti_sn=sure_limiti_sn,
                              profil=profil, trafik_kaynagi=kaynak)
    rota = s.rotalar[0]
    if rota.duraklar:   # doktor ekipman teslim etmez: merkeze varınca iş biter
        rota.bitis_dk = rota.duraklar[-1].varis_dk
        rota.duraklar[-1].ayrilis_dk = rota.bitis_dk
    return rota, s.atlanan, kaynak


def ay_plani_olustur(yil: int, ay: int, baslangic: dt.date, gunluk_hasta: int = ayarlar.DOKTOR_GUNLUK_HASTA,
                     sure_limiti_sn: int = 2, ilerleme=None) -> tuple[list[DoktorGunu], list[str]]:
    """Ayın baslangic'tan sonraki iş günleri için doktor rotalarını hesaplar (kaydetmez).
    Dönüş: (günler, notlar). ilerleme: isteğe bağlı fonksiyon (oran 0-1, metin)."""
    notlar = []
    dr = doktorlar()
    if dr.empty:
        return [], ["Aktif doktor hesabı yok. Personel sayfasından doktor ekleyin."]
    h = planlanacak_hastalar(yil, ay)
    if h.empty:
        return [], ["Bu ay planlanacak hasta kalmadı (hepsinin kontrolü yapılmış)."]
    gunler = is_gunleri(yil, ay, baslangic)
    if not gunler:
        return [], ["Bu ayda planlanabilecek iş günü kalmadı."]
    d = len(dr)
    grup_sayisi = math.ceil(len(h) / gunluk_hasta)
    if math.ceil(grup_sayisi / d) > len(gunler):          # gün yetmiyor: günlük hasta sayısını artır
        gunluk_hasta = math.ceil(len(h) / (len(gunler) * d))
        grup_sayisi = math.ceil(len(h) / gunluk_hasta)
        notlar.append(f"Kalan iş günü az olduğu için bir doktorun günlük hasta sayısı {gunluk_hasta}'ya çıkarıldı.")
    gruplar = _gruplar(h, grup_sayisi)
    gun_sayisi = math.ceil(len(gruplar) / d)
    # günleri ayın kalanına eşit aralıklarla yay
    secilen = [gunler[(j * len(gunler)) // gun_sayisi] for j in range(gun_sayisi)]
    sonuc = []
    for g, grup in enumerate(gruplar):
        tarih = secilen[g // d]
        doktor = dr.iloc[g % d]
        if ilerleme:
            ilerleme(g / len(gruplar), f"{tarih.strftime('%d.%m')} · {doktor['ad_soyad']} · {len(grup)} hasta")
        rota, atlanan, kaynak = gun_rotasi(grup, tarih, doktor["ad_soyad"], sure_limiti_sn)
        sonuc.append(DoktorGunu(tarih, int(doktor["id"]), doktor["ad_soyad"], rota, atlanan, kaynak))
    return sonuc, notlar


def ay_plani_kaydet(gunler: list[DoktorGunu], yil: int, ay: int, baslangic: dt.date, kullanici_id) -> int:
    """Ayın baslangic'tan sonraki doktor rotalarını yenileriyle değiştirir (öncekiler korunur)."""
    _, son = ay_sinirlari(yil, ay)
    with veritabani.baglanti() as con:
        con.execute("DELETE FROM doktor_rotalari WHERE tarih BETWEEN ? AND ?", (baslangic.isoformat(), son.isoformat()))
        for g in gunler:
            rota_id = con.execute(
                """INSERT INTO doktor_rotalari (tarih, doktor_id, olusturan_id, km, bitis_dk, trafik_kaynagi)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (g.tarih.isoformat(), g.doktor_id, kullanici_id, round(g.rota.km, 2), g.rota.bitis_dk,
                 g.trafik_kaynagi)).lastrowid
            con.executemany(
                """INSERT INTO doktor_rota_duraklari (rota_id, sira, tur, ad, hasta_kodu, enlem, boylam, varis_dk,
                                                      ayrilis_dk) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [(rota_id, s, d.tur, d.ad, d.ad if d.tur == "Hasta" else None, d.enlem, d.boylam, d.varis_dk,
                  d.ayrilis_dk) for s, d in enumerate(g.rota.duraklar)])
    return len(gunler)


def kayitli_gunler(baslangic: dt.date, bitis: dt.date, doktor_id: int | None = None) -> list[DoktorGunu]:
    """Kayıtlı doktor rotaları (tarih sırasıyla)."""
    sql = """SELECT r.*, k.ad_soyad AS doktor FROM doktor_rotalari r JOIN kullanicilar k ON k.id = r.doktor_id
             WHERE r.tarih BETWEEN ? AND ?"""
    p = [baslangic.isoformat(), bitis.isoformat()]
    if doktor_id is not None:
        sql += " AND r.doktor_id = ?"
        p.append(doktor_id)
    rotalar = veritabani.tablo(sql + " ORDER BY r.tarih, r.doktor_id", p)
    if rotalar.empty:
        return []
    duraklar = veritabani.tablo(
        f"SELECT * FROM doktor_rota_duraklari WHERE rota_id IN ({','.join('?' * len(rotalar))}) ORDER BY rota_id, sira",
        [int(i) for i in rotalar["id"]])
    sonuc = []
    for r in rotalar.itertuples():
        rota = optimizasyon.EkipRotasi(r.doktor, km=float(r.km or 0), bitis_dk=int(r.bitis_dk or 0))
        for d in duraklar[duraklar["rota_id"] == r.id].itertuples():
            rota.duraklar.append(optimizasyon.Durak(d.tur, d.ad, d.enlem, d.boylam, int(d.varis_dk),
                                                    int(d.ayrilis_dk), ISLEM if d.tur == "Hasta" else ""))
        sonuc.append(DoktorGunu(dt.date.fromisoformat(r.tarih), int(r.doktor_id), r.doktor, rota,
                                trafik_kaynagi=r.trafik_kaynagi))
    return sonuc


def ay_durumu(yil: int, ay: int) -> pd.DataFrame:
    """Her aktif hasta için bu ayki rutin kontrol durumu: planlanan tarih, doktor, yapıldı mı."""
    ilk, son = ay_sinirlari(yil, ay)
    h = veri_yukle.hastalari_yukle()
    h = h[h["aktif"]]
    plan = {}
    for g in kayitli_gunler(ilk, son):
        for d in g.rota.duraklar:
            if d.tur == "Hasta":
                plan[d.ad] = (g.tarih, g.doktor)
    notlar = veritabani.tablo(
        """SELECT d.hasta_kodu, MAX(d.tarih) AS tarih, k.ad_soyad AS doktor FROM doktor_notlari d
           JOIN kullanicilar k ON k.id = d.kullanici_id WHERE d.tarih BETWEEN ? AND ? GROUP BY d.hasta_kodu""",
        (ilk.isoformat(), son.isoformat())).set_index("hasta_kodu")
    satirlar = []
    for kod, mahalle in zip(h["hasta_kodu"], h["mahalle"]):
        if kod in notlar.index:
            durum = "✅ Yapıldı"
            tarih, doktor = notlar.loc[kod, "tarih"], notlar.loc[kod, "doktor"]
        elif kod in plan:
            durum = "🗓️ Planlandı" if plan[kod][0] >= dt.date.today() else "⚠️ Planlanan gün geçti"
            tarih, doktor = plan[kod][0].isoformat(), plan[kod][1]
        else:
            durum, tarih, doktor = "⬜ Planlanmadı", "", ""
        satirlar.append({"Hasta": kod, "Mahalle": mahalle, "Durum": durum,
                         "Tarih": pd.to_datetime(tarih).strftime("%d.%m.%Y") if tarih else "", "Doktor": doktor})
    return pd.DataFrame(satirlar)
