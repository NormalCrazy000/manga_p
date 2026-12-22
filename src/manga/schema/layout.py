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
