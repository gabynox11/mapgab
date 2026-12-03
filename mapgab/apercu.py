"""Miniature en direct de ce que MapGab voit dans les VM pilotées en arrière-plan (ECM Titanium, WinOLS).
Chaque lecture d'écran par VNC publie une image réduite ; la page l'affiche dans un petit cadre."""
import io
import threading
import time

_E = {"img": None, "src": "", "t": 0.0, "clic": None, "t_clic": 0.0}
_L = threading.Lock()


def clic(x, y):
    """Dernier clic envoyé dans la VM : marqué d'un cercle rouge sur la miniature pendant quelques secondes."""
    _E["clic"], _E["t_clic"] = (int(x), int(y)), time.time()


def publier(img, source):
    try:
        im = img.convert("RGB")
        w0 = im.width
        im.thumbnail((800, 600))
        if _E["clic"] and time.time() - _E["t_clic"] < 6:
            from PIL import ImageDraw
            k = im.width / float(w0)
            x, y = _E["clic"][0] * k, _E["clic"][1] * k
            d = ImageDraw.Draw(im)
            d.ellipse((x - 9, y - 9, x + 9, y + 9), outline=(255, 50, 50), width=3)
        b = io.BytesIO()
        im.save(b, "JPEG", quality=72)
        with _L:
            _E.update(img=b.getvalue(), src=source, t=time.time())
    except Exception:  # noqa  la miniature ne doit jamais gêner le pilotage
        pass


def etat():
    return {"actif": _E["img"] is not None and time.time() - _E["t"] < 25, "source": _E["src"], "t": _E["t"]}


def image():
    with _L:
        return _E["img"]
