"""Schema di project.yaml: impostazioni comuni a tutto il manga."""

from typing import Literal

from pydantic import Field, field_validator

from manga.schema import SchemaModel

_MM_PER_INCH = 25.4


class PageFormat(SchemaModel):
    """Formato fisico della pagina; default B6 (128×182 mm) a 600 dpi."""

    width_mm: float = Field(128, gt=0)
    height_mm: float = Field(182, gt=0)
    dpi: int = Field(600, gt=0)

    def size_px(self) -> tuple[int, int]:
        """Dimensioni della pagina in pixel alla risoluzione di stampa."""
        return (
            round(self.width_mm / _MM_PER_INCH * self.dpi),
            round(self.height_mm / _MM_PER_INCH * self.dpi),
        )


class Fonts(SchemaModel):
    """File di font (in assets/fonts/) per ogni tipo di battuta."""

    speech: str = "animeace2_reg.ttf"
    thought: str = "animeace2_ital.ttf"
    shout: str = "animeace2_bld.ttf"
    narration: str = "ComicNeue-Regular.ttf"


class Project(SchemaModel):
    """Contenuto di project.yaml."""

    title: str
    # `color` fa già parte dello schema per non doverlo cambiare in futuro,
    # ma la pipeline per ora sa fare solo bianco e nero.
    style: Literal["bw", "color"] = "bw"
    reading_direction: Literal["rtl", "ltr"] = "rtl"
    page: PageFormat = Field(default_factory=PageFormat)
    # Nome del checkpoint in models.yaml.
    checkpoint: str = "noobai-xl-1.1"
    variants: int = Field(4, ge=1)
    auto_review: bool = False
    fonts: Fonts = Field(default_factory=Fonts)

    @field_validator("style")
    @classmethod
    def _bw_only(cls, v: str) -> str:
        """Rifiuta `color` finché non è supportato."""
        if v == "color":
            raise ValueError("stile color non ancora supportato: usa bw")
        return v
