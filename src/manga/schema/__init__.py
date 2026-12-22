"""Schemi pydantic dei file YAML di un progetto manga: la "memoria deterministica" della pipeline."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints

# Id di personaggi, oggetti e luoghi: coincide con il nome del file e diventa
# anche il trigger della LoRA, quindi niente spazi né maiuscole.
ID_PATTERN = r"^[a-z0-9][a-z0-9_-]*$"
Id = Annotated[str, StringConstraints(pattern=ID_PATTERN)]


class SchemaModel(BaseModel):
    """Base degli schemi: un campo sconosciuto è un errore, così i refusi non passano in silenzio."""

    # coerce_numbers_to_str: `title: 1984` o `text: 100` sono testo, non un errore.
    model_config = ConfigDict(extra="forbid", coerce_numbers_to_str=True)
