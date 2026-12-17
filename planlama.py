"""
Bir tarih için rota hesaplamanın ortak adımları.
Hem Rota Planlama sayfası hem de otomatik günlük rota betiği bunu kullanır.
"""

import datetime as dt

import ayarlar
import konum
import optimizasyon
import veri_yukle


def sabit_noktalar():
    """(merkez, 7M Hastanesi) koordinatları; bulunamazsa hata verir."""
    merkez = konum.sabit_konum(ayarlar.MERKEZ)
    lab = konum.sabit_konum(ayarlar.KAN_TESLIM_YERI)
    if merkez is None or lab is None:
        raise RuntimeError("Merkez veya 7M Hastanesi koordinatı yok. Önce araclar/konumlari_bul.py çalıştırın.")
    return merkez, lab


def gunun_verisi(tarih: dt.date, konumsuzlari_varsay: bool = True):
    """(gun, tum_ziyaretler, rotaya_girecek_ziyaretler) döndürür."""
    gun = ayarlar.GUNLER[tarih.weekday()]
    merkez, _ = sabit_noktalar()
    tum = veri_yukle.gunun_ziyaretleri(gun)
    if konumsuzlari_varsay:
        z = veri_yukle.konumsuzlari_merkeze_yerlestir(tum, merkez)
    else:
        z = tum.dropna(subset=["enlem"])
    return gun, tum, z


def hesapla(z, sure_limiti_sn: int = 10, trafik: tuple | None = None, profil: dict | None = None,
            trafik_kaynagi: str | None = None):
    """(optimize, mevcut_bolge_sistemi) çözümlerini döndürür. Optimize çözüm mevcut sistemden kötü olamaz.
    trafik: anlık trafik çarpanları (bugünün rotası için); profil: geçmiş trafik yoğunluğu profili (o günün
    haftanın günü için, trafik_profili.gun_profili). İki sistem de aynı trafikle hesaplanır."""
    merkez, lab = sabit_noktalar()
    eski = _teslime_uydur(lambda pay: optimizasyon.mevcut_sistem_coz(
        z, merkez, lab, sure_limiti_sn=max(3, sure_limiti_sn // 2), trafik=trafik, profil=profil,
        trafik_kaynagi=trafik_kaynagi, teslim_payi=pay), profil)
    yeni = _teslime_uydur(lambda pay: optimizasyon.rota_coz(
        z, merkez, lab, sure_limiti_sn=sure_limiti_sn, baslangic=eski, trafik=trafik, profil=profil,
        trafik_kaynagi=trafik_kaynagi, teslim_payi=pay), profil)
    return yeni, eski


def _teslime_uydur(coz, profil, en_fazla_deneme: int = 3):
    """Saate bağlı trafikle (profil) yeniden zamanlamada kan teslimi 12:15'i geçerse, teslim sınırları aşım kadar
    (+2 dk) öne çekilerek yeniden çözülür. Öne çekme yeni bir hastanın rotaya sığmamasına yol açarsa önceki çözüm
    korunur (aşım ekranda uyarı olarak gösterilir). Trafiksiz / anlık trafikte saatler değişmediği için gerekmez."""
    sonuc = coz(0)
    if not profil:
        return sonuc
    pay = 0
    for _ in range(en_fazla_deneme):
        asim = sonuc.kan_siniri_asimi_dk
        if asim <= 0:
            break
        pay += asim + 2
        aday = coz(pay)
        if len(aday.atlanan) > len(sonuc.atlanan):
            break
        sonuc = aday
    return sonuc
