"""
Doktor rotaları (Yönetici): doktorların aylık rutin kontrol planı.
  1. Ay seçilir; o ayın kayıtlı planı ve her hastanın kontrol durumu gösterilir.
  2. "Aylık planı oluştur": bu ay görülmemiş hastalar günlere ve doktorlara dağıtılır, her gün için rota çözülür.
  3. Yönetici inceleyip kaydeder; doktorlar planı "Rotam" sayfasında görür.
"""

import datetime as dt

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

import ayarlar
import doktor_planlama as dp
import harita
import konum
import optimizasyon
import oturum
import veritabani
from ayarlar import saat

kullanici = oturum.rol_gerekli("yonetici")
st.title("🩺 Doktor Rotaları")
st.caption(f"Doktorlar hemşire ekiplerinden ayrı araçla çıkar. Her aktif hasta her takvim ayında bir kez rutin "
           f"kontrolden geçer ({ayarlar.DOKTOR_ZIYARET_DK} dk). Acil doktor ziyaretleri bu plana girmez.")

AYLAR = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım",
         "Aralık"]
bugun = dt.date.today()
bu_ay = (bugun.year, bugun.month)
gelecek_ay = (bugun.year + 1, 1) if bugun.month == 12 else (bugun.year, bugun.month + 1)

with st.sidebar:
    yil, ay = st.radio("Ay", [bu_ay, gelecek_ay], format_func=lambda a: f"{AYLAR[a[1] - 1]} {a[0]}")
    gunluk = st.slider("Bir doktorun günde en fazla hastası", 3, 12, ayarlar.DOKTOR_GUNLUK_HASTA)
    olustur = st.button("Aylık planı oluştur", type="primary", width="stretch")
    st.caption("Plan yarından itibaren (gelecek ay için ayın başından) yapılır; geçmiş günlerin planı ve "
               "kontrolü yapılmış hastalar korunur.")

ilk, son = dp.ay_sinirlari(yil, ay)
baslangic = max(ilk, bugun + dt.timedelta(days=1))
merkez, lab = konum.sabit_konum(ayarlar.MERKEZ), konum.sabit_konum(ayarlar.KAN_TESLIM_YERI)


def gunler_tablosu(gunler: list[dp.DoktorGunu]) -> pd.DataFrame:
    return pd.DataFrame([{
        "Tarih": f"{g.tarih.strftime('%d.%m.%Y')} {ayarlar.GUN_TAM_ADLARI[ayarlar.GUNLER[g.tarih.weekday()]]}",
        "Doktor": g.doktor, "Hasta": g.rota.hasta_sayisi,
        "Hastalar": ", ".join(d.ad for d in g.rota.duraklar if d.tur == "Hasta"),
        "Yol (km)": round(g.rota.km), "Merkeze dönüş": saat(g.rota.bitis_dk) if g.rota.duraklar else "-",
    } for g in gunler])


def gun_goster(gunler: list[dp.DoktorGunu], anahtar: str):
    if not gunler:
        return
    secim = st.selectbox("Haritada göster", range(len(gunler)), key=anahtar,
                         format_func=lambda i: f"{gunler[i].tarih.strftime('%d.%m.%Y')} · {gunler[i].doktor} · "
                                               f"{gunler[i].rota.hasta_sayisi} hasta")
    g = gunler[secim]
    st.markdown(harita.ekip_basligi(secim % len(harita.RENKLER), g.rota))
    sol, sag = st.columns([3, 2])
    with sol:
        components.html(harita.rota_haritasi(optimizasyon.Sonuc([g.rota], [], True), merkez, lab).get_root().render(),
                        height=430)
    with sag:
        t = harita.rota_tablosu(g.rota).drop(columns=["Kan"])
        t.loc[t.index[-1], "Yapılacak"] = "Merkeze dönüş"
        st.dataframe(t, hide_index=True, width="stretch")
        if g.trafik_kaynagi:
            st.caption(f"Yol süreleri: {g.trafik_kaynagi}")


# ---------------------------------------------------------------------------
# Yeni plan
# ---------------------------------------------------------------------------
if olustur:
    cubuk = st.progress(0.0, text="Doktor rotaları hesaplanıyor…")
    gunler, notlar = dp.ay_plani_olustur(yil, ay, baslangic, gunluk,
                                         ilerleme=lambda o, m: cubuk.progress(o, text=f"Hesaplanıyor: {m}"))
    cubuk.empty()
    st.session_state["doktor_plani"] = {"anahtar": (yil, ay, baslangic), "gunler": gunler, "notlar": notlar}

taslak = st.session_state.get("doktor_plani")
if taslak and taslak["anahtar"] == (yil, ay, baslangic):
    st.subheader(f"Yeni plan · {AYLAR[ay - 1]} {yil} (kaydedilmedi)")
    for n in taslak["notlar"]:
        st.info(n)
    gunler = taslak["gunler"]
    if gunler:
        atlanan = [k for g in gunler for k in g.atlanan]
        asim = [g for g in gunler if g.mesai_asimi_dk > 0]
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Hasta", sum(g.rota.hasta_sayisi for g in gunler))
        c2.metric("Doktor-gün", len(gunler))
        c3.metric("Toplam yol", f"{sum(g.rota.km for g in gunler):.0f} km")
        c4.metric("En geç dönüş", saat(max(g.rota.bitis_dk for g in gunler)))
        if atlanan:
            st.error(f"Rotaya sığmayan hastalar: {', '.join(atlanan)}. Günlük hasta sayısını azaltıp yeniden deneyin.")
        for g in asim:
            st.warning(f"{g.tarih.strftime('%d.%m')} · {g.doktor}: merkeze dönüş {saat(g.rota.bitis_dk)}, "
                       f"{ayarlar.DOKTOR_MESAI_BITIS} sınırını {g.mesai_asimi_dk} dk aşıyor. Günlük hasta sayısını "
                       "azaltmayı deneyin.")
        st.dataframe(gunler_tablosu(gunler), hide_index=True, width="stretch")
        gun_goster(gunler, "taslak_gun")
        if st.button("💾 Planı kaydet ve doktorlara gönder", type="primary"):
            n = dp.ay_plani_kaydet(gunler, yil, ay, baslangic, kullanici["id"])
            veritabani.iz_kaydi(kullanici["id"], "Doktor planı kaydedildi",
                                f"{AYLAR[ay - 1]} {yil} · {baslangic.isoformat()} sonrası · {n} doktor-gün")
            del st.session_state["doktor_plani"]
            st.success("Plan kaydedildi; doktorlar **Rotam** sayfasında görür.")
            st.rerun()
    st.divider()

# ---------------------------------------------------------------------------
# Kayıtlı plan ve hasta durumu
# ---------------------------------------------------------------------------
st.subheader(f"Kayıtlı plan · {AYLAR[ay - 1]} {yil}")
kayitli = dp.kayitli_gunler(ilk, son)
if not kayitli:
    st.info("Bu ay için kayıtlı doktor planı yok. Soldan **Aylık planı oluştur**'a basın.")
else:
    st.dataframe(gunler_tablosu(kayitli), hide_index=True, width="stretch")
    gun_goster(kayitli, "kayitli_gun")

st.subheader("Hastaların bu ayki kontrol durumu")
durum = dp.ay_durumu(yil, ay)
if not durum.empty:
    sayim = durum["Durum"].value_counts()
    st.caption(" · ".join(f"{k}: {v}" for k, v in sayim.items()))
    st.dataframe(durum, hide_index=True, width="stretch")
st.caption("Bir hastanın kontrolü, doktor o ay içinde **Hasta Takibi** sayfasında muayene notu kaydedince "
           "'Yapıldı' sayılır. Plan yeniden oluşturulduğunda yapılmış kontroller tekrar planlanmaz.")
