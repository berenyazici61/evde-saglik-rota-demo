"""Doktorun rutin kontrol rotası: seçilen gündeki duraklar, harita ve ayın kalan günleri. (Doktor)"""

import datetime as dt

import streamlit as st
import streamlit.components.v1 as components

import ayarlar
import doktor_planlama as dp
import harita
import konum
import optimizasyon
import oturum
import veri_yukle
import veritabani
from ayarlar import saat
from optimizasyon import OGLE

kullanici = oturum.rol_gerekli("doktor")
st.title("🩺 Rotam")

tarih = st.date_input("Tarih", value=dt.date.today(), format="DD.MM.YYYY")
gunler = dp.kayitli_gunler(tarih, tarih, kullanici["id"])

if not gunler or not gunler[0].rota.hasta_sayisi:
    st.info(f"{tarih.strftime('%d.%m.%Y')} için size planlanmış rutin kontrol yok.")
else:
    g = gunler[0]
    rota = g.rota
    gorulen = set(veritabani.tablo("SELECT hasta_kodu FROM doktor_notlari WHERE tarih = ?",
                                   (tarih.isoformat(),))["hasta_kodu"])
    hastalar = veri_yukle.hastalari_yukle(sadece_aktif=False).set_index("hasta_kodu")
    hasta_duraklari = [d for d in rota.duraklar if d.tur == "Hasta"]
    biten = sum(d.ad in gorulen for d in hasta_duraklari)
    c1, c2, c3 = st.columns(3)
    c1.metric("Kontrol", f"{biten} / {len(hasta_duraklari)}")
    c2.metric("Yol", f"{rota.km:.0f} km")
    c3.metric("Merkeze dönüş", saat(rota.bitis_dk))
    st.progress(biten / max(1, len(hasta_duraklari)))

    sira = 0
    for i, d in enumerate(rota.duraklar):
        if d.tur == "Merkez":
            st.markdown(f"🏠 **{saat(d.varis_dk)}** · " + ("Merkezden çıkış" if i == 0 else "Merkeze dönüş"))
        elif d.tur == OGLE:
            st.markdown(f"🍽️ **{saat(d.varis_dk)}–{saat(d.ayrilis_dk)}** · Öğle arası")
        elif d.tur == "Hasta":
            sira += 1
            h = hastalar.loc[d.ad] if d.ad in hastalar.index else None
            with st.container(border=True):
                st.markdown(f"{'✅' if d.ad in gorulen else '⬜'} **{sira}. {d.ad}** · "
                            f"{saat(d.varis_dk)}–{saat(d.ayrilis_dk)}"
                            + (f" · {h['tani']}" if h is not None and h["tani"] else ""))
                if h is not None:
                    st.caption(f"📍 {h['mahalle']} · {h['konum_tarifi']}")
    with st.expander("Haritada göster"):
        merkez, lab = konum.sabit_konum(ayarlar.MERKEZ), konum.sabit_konum(ayarlar.KAN_TESLIM_YERI)
        components.html(harita.rota_haritasi(optimizasyon.Sonuc([rota], [], True), merkez, lab).get_root().render(),
                        height=420)
        st.caption("Noktalar gizlilik gereği temsilidir (gerçek evin ~200 m çevresi). Evi tarife göre bulun.")
    st.caption("Kontrolü bitirdiğiniz hasta için **Hasta Takibi** sayfasından muayene notu kaydedin; burada ✅ "
               "olarak görünür ve o ayın kontrolü yapılmış sayılır.")

# Ayın kalan günleri
ilk, son = dp.ay_sinirlari(tarih.year, tarih.month)
kalan = [x for x in dp.kayitli_gunler(dt.date.today(), son, kullanici["id"]) if x.rota.hasta_sayisi]
if kalan:
    st.subheader("Bu ay planlanan günlerim")
    for x in kalan:
        st.markdown(f"- **{x.tarih.strftime('%d.%m.%Y')}** "
                    f"{ayarlar.GUN_TAM_ADLARI[ayarlar.GUNLER[x.tarih.weekday()]]} · {x.rota.hasta_sayisi} hasta · "
                    f"dönüş {saat(x.rota.bitis_dk)}")
