"""Schema delle schede personaggio (characters/<id>.yaml)."""

from manga.schema.prop import Prop


class Character(Prop):
    """Scheda di un personaggio: come un oggetto, più gli abiti."""

    # Nome dell'outfit → tag degli abiti; la vignetta sceglie quale indossa.
    outfits: dict[str, list[str]] = {}
