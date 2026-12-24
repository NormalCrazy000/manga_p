"""Retini: i grigi medi diventano punti neri su bianco, come nei manga stampati."""

import numpy as np
from PIL import Image, ImageChops, ImageFilter

# Linee di punti per pollice: un retino medio, leggibile anche in formato B6.
LINES_PER_INCH = 60

# Sotto e sopra questi grigi il disegno è già nero (linee, campiture) o bianco, e resta com'è.
BLACK, WHITE = 50, 235
# Una linea si riconosce dal contrasto con ciò che ha intorno, non da quanto è nera: a punti, una
# linea grigia si spezzerebbe e i bordi sfumati sembrerebbero seghettati. Le ombre irregolari
# restano sotto questo contrasto e diventano punti.
CONTRAST = 80
# Quanto lontano guardare, in distanze tra i punti: 3 pixel a 600 dpi.
EDGE = 0.3


def _screen(height: int, width: int, pitch: float) -> np.ndarray:
    """Soglia di ogni pixel, da 0 a 255: una griglia di punti a 45°, a distanza pitch."""
    y, x = np.ogrid[:height, :width]
    k = 2 * np.pi / (pitch * np.sqrt(2))
    wave = (np.cos(k * (x + y)) + np.cos(k * (x - y))).astype(np.float32)
    # Si rendono le soglie equiprobabili: così la parte bianca è proporzionale al grigio.
    levels = np.linspace(0, 1, 256)
    return np.interp(wave, np.quantile(wave[:256, :256], levels), levels * 255)


def _lines(art: np.ndarray, pitch: float) -> np.ndarray:
    """Pixel delle linee e dei loro bordi: quelli con un forte contrasto nelle vicinanze."""
    image = Image.fromarray(art)
    size = 2 * round(EDGE * pitch) + 1
    lightest, darkest = image.filter(ImageFilter.MaxFilter(size)), image.filter(ImageFilter.MinFilter(size))
    return np.asarray(ImageChops.subtract(lightest, darkest)) > CONTRAST


def screentone(art: np.ndarray, pitch: float, intensity: float) -> np.ndarray:
    """Applica il retino ai grigi medi; intensity va da 0 (grigi originali) a 1 (punti neri su bianco)."""
    dots = np.where(art > _screen(*art.shape, pitch), 255.0, 0.0)
    toned = np.rint(art + (dots - art) * intensity).astype(np.uint8)
    keep = (art < BLACK) | (art > WHITE) | _lines(art, pitch)
    return np.where(keep, art, toned)
