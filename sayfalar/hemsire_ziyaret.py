"""
Hemşire ziyaret kaydı: günün hastaları, doktor talimatları, vital bulgu girişi. (Hemşire)
Telefonda rahat kullanılsın diye tek sütunlu tasarlandı.
"""

import datetime as dt
import re

import pandas as pd
import streamlit as st

import ayarlar
import oturum
import rota_kayit
import veri_yukle
import veritabani

kullanici = oturum.rol_gerekli("hemsire")
st.title("🩺 Ziyaret Kaydı")

tarih = st.date_input("Tarih", value=dt.date.today(), format="DD.MM.YYYY")
gun = ayarlar.GUNLER[tarih.weekday()]
tarih_str = tarih.isoformat()

ziyaretler = veri_yukle.gunun_ziyaretleri(gun)

# Kayıtlı rota varsa: ekibimin hastaları rota sırasıyla en üstte
kayit = rota_kayit.yukle(tarih_str)
ekip_no = kullanici.get("ekip_no")
ekip_sirasi = []
if kayit and ekip_no and ekip_no <= len(kayit[1].rotalar):
    ekip_sirasi = [d.ad for d in kayit[1].rotalar[ekip_no - 1].duraklar if d.tur == "Hasta"]
    st.caption(f"Ekip {ekip_no} rotasında {len(ekip_sirasi)} hasta var (rota sırasıyla listelenir). "
               f"Günün toplam ziyareti: {len(ziyaretler)}.")
else:
    st.caption(f"{ayarlar.GUN_TAM_ADLARI[gun]} günü planlanan ziyaret: {len(ziyaretler)} · "
               "Bu tarih için kayıtlı rota yok, günün tüm hastaları listeleniyor.")

# Son doktor talimatı (hasta başına en yeni)
notlar = veritabani.doktor_notlari()
talimatlar = (notlar.dropna(subset=["hemsire_talimati"])
              .loc[lambda d: d["hemsire_talimati"].str.strip() != ""]
              .drop_duplicates("hasta_kodu").set_index("hasta_kodu")["hemsire_talimati"])
bugun_kaydedilen = set(veritabani.ziyaret_kayitlari(tarih=tarih_str)["hasta_kodu"])

liste = ziyaretler.assign(
    talimat=ziyaretler["hasta_kodu"].map(lambda k: talimatlar.get(k, "")),
    durum=ziyaretler["hasta_kodu"].map(lambda k: "✅" if k in bugun_kaydedilen else ""),
    islemler=ziyaretler["islemler"].str.replace(";", ", "),
)
with st.expander("Günün hasta listesi", expanded=False):
    st.dataframe(liste[["durum", "hasta_kodu", "mahalle", "islemler", "talimat"]],
                 column_config={"durum": "Kayıt", "hasta_kodu": "Hasta", "mahalle": "Mahalle",
                                "islemler": "Planlanan işlemler", "talimat": "Doktor talimatı"},
                 hide_index=True, width="stretch")

# ---------------------------------------------------------------------------
# Kayıt formu
# ---------------------------------------------------------------------------
st.subheader("Yeni ziyaret kaydı")
tum_hastalar = veri_yukle.hastalari_yukle()
planli = list(ziyaretler["hasta_kodu"])
gunun_digerleri = [k for k in planli if k not in ekip_sirasi]
digerleri = [k for k in tum_hastalar["hasta_kodu"] if k not in planli]
mahalleler = tum_hastalar.set_index("hasta_kodu")["mahalle"]


def hasta_etiketi(k: str) -> str:
    if k in ekip_sirasi:
        on = f"{ekip_sirasi.index(k) + 1}. "
    elif k in planli:
        on = "(başka ekip) " if ekip_sirasi else ""
    else:
        on = "(bugün planlı değil) "
    return f"{on}{k} · {mahalleler.get(k, '')}" + (" ✅" if k in bugun_kaydedilen else "")


# İlk kaydı girilmemiş hasta seçili gelsin
secenekler = ekip_sirasi + gunun_digerleri + digerleri
ilk = next((i for i, k in enumerate(secenekler) if k not in bugun_kaydedilen), 0)
hasta = st.selectbox("Hasta", secenekler, index=ilk, format_func=hasta_etiketi)

plan = ziyaretler.set_index("hasta_kodu")["islemler"].get(hasta, veri_yukle.VARSAYILAN_ISLEM).split(";")
if hasta in talimatlar.index:
    st.info(f"**Doktor talimatı:** {talimatlar[hasta]}")

tum_islemler = list(veritabani.islem_turleri()["islem"])
with st.form(f"ziyaret_{hasta}_{tarih_str}", clear_on_submit=True):
    yapilan = st.multiselect("Yapılan işlemler", tum_islemler, default=[i for i in plan if i in tum_islemler])
    a, b = st.columns(2)
    tansiyon = a.text_input("Tansiyon (büyük/küçük)", placeholder="120/80")
    nabiz = b.number_input("Nabız (/dk)", min_value=20, max_value=250, value=None, step=1)
    ates = a.number_input("Ateş (°C)", min_value=30.0, max_value=45.0, value=None, step=0.1, format="%.1f")
    seker = b.number_input("Kan şekeri (mg/dL)", min_value=20, max_value=800, value=None, step=1)
    spo2 = a.number_input("SpO₂ (%)", min_value=50, max_value=100, value=None, step=1)
    not_ = st.text_area("Notlar", height=90)
    kaydet = st.form_submit_button("Kaydet", type="primary", width="stretch")

def form_hatasi(tansiyon: str, yapilan: list) -> str | None:
    if tansiyon and not re.fullmatch(r"\s*\d{2,3}\s*/\s*\d{2,3}\s*", tansiyon):
        return "Tansiyonu 120/80 biçiminde yazın."
    if not yapilan:
        return "En az bir yapılan işlem seçin."
    return None


if kaydet:
    if hata := form_hatasi(tansiyon, yapilan):
        st.error(hata)
    else:
        veritabani.ziyaret_kaydi_ekle({
            "hasta_kodu": hasta, "tarih": tarih_str, "kullanici_id": kullanici["id"],
            "yapilan_islemler": ";".join(yapilan), "tansiyon": tansiyon.replace(" ", "") or None,
            "nabiz": nabiz, "ates": ates, "seker": seker, "spo2": spo2, "notlar": not_.strip() or None,
        })
        veritabani.iz_kaydi(kullanici["id"], "Ziyaret kaydı eklendi", f"{hasta} · {tarih_str}")
        st.success(f"{hasta} için ziyaret kaydedildi.")
        st.rerun()

# ---------------------------------------------------------------------------
# Bugün girdiğim kayıtlar
# ---------------------------------------------------------------------------
st.subheader("Bu tarihte girdiğim kayıtlar")
benim = veritabani.ziyaret_kayitlari(tarih=tarih_str, kullanici_id=kullanici["id"])
if benim.empty:
    st.caption("Henüz kayıt yok.")
else:
    st.dataframe(
        benim.assign(yapilan_islemler=benim["yapilan_islemler"].str.replace(";", ", "),
                     duzeltme=benim["duzeltme"].map(lambda n: f"✏️ {n}" if n else "")),
        column_order=["hasta_kodu", "yapilan_islemler", "tansiyon", "nabiz", "ates", "seker", "spo2", "notlar",
                      "kayit_zamani", "duzeltme"],
        column_config={"hasta_kodu": "Hasta", "yapilan_islemler": "İşlemler", "tansiyon": "TA", "nabiz": "Nabız",
                       "ates": "Ateş", "seker": "Şeker", "spo2": "SpO₂", "notlar": "Not", "kayit_zamani": "Saat",
                       "duzeltme": "Düzeltildi"},
        hide_index=True, width="stretch",
    )

    # -----------------------------------------------------------------------
    # Düzeltme / iptal: yalnızca kendi kaydı, ziyaretten sonra en fazla ZIYARET_DUZELTME_GUN gün. Eski hali saklanır.
    # -----------------------------------------------------------------------
    st.subheader("Kaydı düzelt veya iptal et")
    kayitlar = benim.set_index("id")
    secim = st.selectbox("Düzeltilecek kayıt", list(kayitlar.index), key="duzelt_secim",
                         format_func=lambda i: f"{kayitlar.loc[i, 'hasta_kodu']} · saat "
                                               f"{str(kayitlar.loc[i, 'kayit_zamani'])[11:16]} · "
                                               f"{kayitlar.loc[i, 'yapilan_islemler'].replace(';', ', ')}")
    k = kayitlar.loc[secim].to_dict()
    engel = veritabani.ziyaret_kaydi_duzeltilebilir_mi(k, kullanici["id"])
    if engel:
        st.info(engel)
    else:
        def sayi(v, tip):
            return None if v is None or pd.isna(v) else tip(v)

        with st.form(f"duzelt_{secim}"):
            st.caption(f"{k['hasta_kodu']} · eski değerler aşağıda dolu gelir; yanlış olanı değiştirin.")
            d_yapilan = st.multiselect("Yapılan işlemler", tum_islemler,
                                       default=[i for i in (k["yapilan_islemler"] or "").split(";")
                                                if i in tum_islemler])
            a, b = st.columns(2)
            d_tansiyon = a.text_input("Tansiyon (büyük/küçük)", value=k["tansiyon"] or "")
            d_nabiz = b.number_input("Nabız (/dk)", min_value=20, max_value=250, value=sayi(k["nabiz"], int), step=1)
            d_ates = a.number_input("Ateş (°C)", min_value=30.0, max_value=45.0, value=sayi(k["ates"], float),
                                    step=0.1, format="%.1f")
            d_seker = b.number_input("Kan şekeri (mg/dL)", min_value=20, max_value=800, value=sayi(k["seker"], int),
                                     step=1)
            d_spo2 = a.number_input("SpO₂ (%)", min_value=50, max_value=100, value=sayi(k["spo2"], int), step=1)
            d_not = st.text_area("Notlar", value=k["notlar"] or "", height=90)
            d_neden = st.text_input("Düzeltme nedeni (zorunlu)", placeholder="ör. şeker değeri yanlış yazılmış")
            duzelt = st.form_submit_button("Düzeltmeyi kaydet", type="primary", width="stretch")
        if duzelt:
            if hata := form_hatasi(d_tansiyon, d_yapilan):
                st.error(hata)
            elif not d_neden.strip():
                st.error("Düzeltme nedenini yazın.")
            else:
                degisti = veritabani.ziyaret_kaydi_duzelt(int(secim), {
                    "yapilan_islemler": ";".join(d_yapilan), "tansiyon": d_tansiyon.replace(" ", "") or None,
                    "nabiz": d_nabiz, "ates": d_ates, "seker": d_seker, "spo2": d_spo2,
                    "notlar": d_not.strip() or None}, kullanici["id"], d_neden)
                if degisti:
                    veritabani.iz_kaydi(kullanici["id"], "Ziyaret kaydı düzeltildi",
                                        f"{k['hasta_kodu']} · {k['tarih']} · neden: {d_neden.strip()[:80]}")
                    st.success("Düzeltme kaydedildi. Eski hali saklandı; doktor düzeltmeyi görebilir.")
                    st.rerun()
                else:
                    st.info("Hiçbir değer değişmedi.")

        with st.expander("Kaydı iptal et (yanlış hastaya ya da yanlış güne girildiyse)"):
            i_neden = st.text_input("İptal nedeni (zorunlu)", key=f"iptal_neden_{secim}",
                                    placeholder="ör. yanlış hasta seçilmiş")
            i_onay = st.checkbox("Bu kaydı iptal etmek istiyorum", key=f"iptal_onay_{secim}")
            if st.button("Kaydı iptal et", key=f"iptal_dugme_{secim}", disabled=not (i_onay and i_neden.strip())):
                veritabani.ziyaret_kaydi_iptal(int(secim), kullanici["id"], i_neden)
                veritabani.iz_kaydi(kullanici["id"], "Ziyaret kaydı iptal edildi",
                                    f"{k['hasta_kodu']} · {k['tarih']} · neden: {i_neden.strip()[:80]}")
                st.success("Kayıt iptal edildi. Hasta yeniden 'kaydı girilmemiş' görünür; silinmedi, geçmişte "
                           "saklanır.")
                st.rerun()
    st.caption(f"Kendi kayıtlarınızı ziyaretten sonra en fazla {ayarlar.ZIYARET_DUZELTME_GUN} gün içinde "
               "düzeltebilirsiniz. Eski değerler ve neden saklanır; doktor görebilir.")
