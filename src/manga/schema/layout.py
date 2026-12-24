"""Schema dei template di layout (assets/layouts/<nome>.yaml)."""

from typing import Annotated

from pydantic import Field

from manga.schema import SchemaModel
from manga.schema.project import PageFormat

# Coordinata relativa alla pagina: 0 = bordo sinistro/alto, 1 = bordo destro/basso.
Coord = Annotated[float, Field(ge=0, le=1)]


class Cell(SchemaModel):
    """Cella del layout: un poligono, quindi anche con bordi obliqui."""

    polygon: list[tuple[Coord, Coord]] = Field(min_length=3)

    def size_px(self, page: PageFormat) -> tuple[int, int]:
        """Formato della vignetta: larghezza e altezza in pixel del riquadro che contiene la cella."""
        xs = [x for x, _ in self.polygon]
        ys = [y for _, y in self.polygon]
        width, height = page.size_px()
        return round((max(xs) - min(xs)) * width), round((max(ys) - min(ys)) * height)


class Layout(SchemaModel):
    """Template di pagina; le celle sono elencate in ordine di lettura (`cell: 1` è la prima)."""

    cells: list[Cell] = Field(min_length=1)

    def with_margin(self, page: PageFormat) -> "Layout":
        """Il layout con le vignette a page.margin_mm dal bordo; se non è indicato, com'è nel template."""
        if page.margin_mm is None:
            return self
        points = [p for cell in self.cells for p in cell.polygon]
        # Per x e per y: inizio e ampiezza dell'area delle celle, e margine come frazione della pagina.
        axes = []
        for values, size in zip(zip(*points), (page.width_mm, page.height_mm)):
            low, margin = min(values), page.margin_mm / size
            axes.append((low, max(values) - low, margin))
        # Si allarga o stringe tutto insieme: anche lo spazio tra le vignette cambia in proporzione.
        def move(point: tuple[float, float]) -> tuple[float, ...]:
            """Porta un punto dall'area del template a quella tra i margini."""
            return tuple(m + (v - low) / span * (1 - 2 * m) for v, (low, span, m) in zip(point, axes))

        return Layout(cells=[Cell(polygon=[move(p) for p in cell.polygon]) for cell in self.cells])
