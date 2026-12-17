"""
Geçmiş trafik yoğunluğu profili (harita_verisi/trafik_profili.json; araclar/trafik_profili_indir.py üretir).

İki veri seti vardır: '1_hafta' (bir haftanın verisi) ve '3_hafta' (üç haftanın ortalaması). Her biri için
haftanın her günü ve 08:00–18:00 arasındaki her 30 dakikalık dilimde, her trafik bölgesinin yol süresi çarpanı
(≥ 1) tutulur. Yarının rotası, yola çıkılan saatin dilimindeki çarpanlarla hesaplanır.
"""

import datetime as dt
import json
from pathlib import Path

DOSYA = Path(__file__).parent / "harita_verisi" / "trafik_profili.json"
VERI_SETLERI = {
    "1_hafta": "1 haftalık trafik yoğunluğu verisine göre",
    "3_hafta": "3 haftalık trafik yoğunluğu verisine göre",
}
_onbellek: dict = {"zaman": None, "veri": None}


def yukle() -> dict | None:
    if not DOSYA.exists():
        return None
    zaman = DOSYA.stat().st_mtime
    if _onbellek["zaman"] != zaman:
        _onbellek.update(zaman=zaman, veri=json.loads(DOSYA.read_text(encoding="utf-8")))
    return _onbellek["veri"]


def var_mi(veri_seti: str) -> bool:
    v = yukle()
    return bool(v and v["veri_setleri"].get(veri_seti, {}).get("gunler"))


def gun_profili(veri_seti: str, gun: str) -> dict | None:
    """{dilim başlangıcı (dk): bölge çarpanları (tuple)} ya da None."""
    v = yukle()
    if not v:
        return None
    gunler = v["veri_setleri"].get(veri_seti, {}).get("gunler", {})
    if gun not in gunler:
        return None
    return {int(d): tuple(c) for d, c in gunler[gun].items()}


def dilim_carpani(profil: dict, dk: int) -> tuple:
    """Verilen saatin (dk) dilimindeki çarpanlar; profil dışındaki saatlerde en yakın dilim."""
    dilimler = sorted(profil)
    d = max([x for x in dilimler if x <= dk] or [dilimler[0]])
    return profil[d]


def ortalama(profil: dict, bas: int = 9 * 60, son: int = 15 * 60) -> tuple:
    """Çalışma saatlerinin (varsayılan 09:00–15:00) ortalama çarpanları: rota bununla optimize edilir."""
    secilen = [c for d, c in profil.items() if bas <= d < son] or list(profil.values())
    return tuple(round(sum(x) / len(secilen), 3) for x in zip(*secilen))


def aciklama(veri_seti: str) -> str:
    """Örn. '1 haftalık trafik yoğunluğu verisine göre (20.07–26.07.2026)'."""
    v = yukle()
    ad = VERI_SETLERI[veri_seti]
    if not v or veri_seti not in v["veri_setleri"]:
        return ad
    bas = dt.date.fromisoformat(v["veri_setleri"][veri_seti]["bas"])
    son = dt.date.fromisoformat(v["veri_setleri"][veri_seti]["son"])
    return f"{ad} ({bas.strftime('%d.%m')}–{son.strftime('%d.%m.%Y')})"
