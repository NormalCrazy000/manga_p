"""Test del caricamento di un intero progetto: errori con file e riga, riferimenti incrociati."""

from pathlib import Path

import pytest

from manga.project import ProjectError, load_layouts, load_project, new_project

REPO = Path(__file__).resolve().parent.parent
LAYOUTS = REPO / "assets/layouts"

PROJECT = "title: Prova\n"
AIKO = """\
id: aiko
name: Aiko
appearance: [1girl, black hair]
outfits:
  scuola: [school uniform]
"""
REN = "id: ren\nname: Ren\nappearance: [1boy]\n"
SPADA = "id: spada\nname: Spada\nappearance: [katana]\n"
AULA = "id: aula\nname: Aula\ntags: [classroom]\n"
PAGE = """\
layout: 2-orizzontali
panels:
  - cell: 1
    shot: medium
    location: aula
    characters:
      - id: aiko
        outfit: scuola
    props: [spada]
    dialogues:
      - speaker: aiko
        text: Ciao!
  - cell: 2
    shot: close-up
    characters:
      - id: ren
"""


def write_project(root: Path, **overrides: str) -> Path:
    """Scrive un progetto valido in root; overrides sostituisce i file (percorso → testo)."""
    files = {
        "project.yaml": PROJECT,
        "characters/aiko.yaml": AIKO,
        "characters/ren.yaml": REN,
        "props/spada.yaml": SPADA,
        "locations/aula.yaml": AULA,
        "pages/p001.yaml": PAGE,
        **overrides,
    }
    for rel, text in files.items():
        f = root / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
    return root


def errors_of(root: Path) -> list[str]:
    """Errori restituiti da load_project per il progetto in root."""
    with pytest.raises(ProjectError) as e:
        load_project(root, LAYOUTS)
    return e.value.errors


def test_load_valid_project(tmp_path):
    """Un progetto valido si carica con tutte le schede indicizzate per id."""
    p = load_project(write_project(tmp_path), LAYOUTS)
    assert p.project.title == "Prova"
    assert set(p.characters) == {"aiko", "ren"}
    assert set(p.props) == {"spada"} and set(p.locations) == {"aula"}
    assert list(p.pages) == ["p001"]
    assert len(p.layouts["2-orizzontali"].cells) == 2


def test_pages_sorted_by_name(tmp_path):
    """Le pagine sono in ordine di nome file: p001, p002, …"""
    page = "layout: splash\npanels:\n  - {cell: 1, shot: wide}\n"
    root = write_project(tmp_path, **{"pages/p002.yaml": page, "pages/p010.yaml": page})
    assert list(load_project(root, LAYOUTS).pages) == ["p001", "p002", "p010"]


def test_error_has_file_line_and_field(tmp_path):
    """Un errore di schema riporta file, riga e campo."""
    bad = PAGE.replace("shot: close-up", "shot: primo-piano")
    [err] = errors_of(write_project(tmp_path, **{"pages/p001.yaml": bad}))
    assert err.startswith(f"{tmp_path / 'pages/p001.yaml'}:14:")
    assert "panels.1.shot" in err


def test_missing_field_points_to_containing_block(tmp_path):
    """Per un campo mancante la riga è quella del blocco che dovrebbe contenerlo."""
    page = PAGE.replace("    shot: close-up\n", "")
    [err] = errors_of(write_project(tmp_path, **{"pages/p001.yaml": page}))
    assert err.startswith(f"{tmp_path / 'pages/p001.yaml'}:13:") and "panels.1.shot" in err


def test_missing_layouts_dir(tmp_path):
    """Senza assets/layouts (comando lanciato fuori dal repo) c'è un solo errore che lo dice."""
    root = write_project(tmp_path / "p")
    with pytest.raises(ProjectError) as e:
        load_project(root, tmp_path / "assets/layouts")
    [err] = e.value.errors
    assert "assets/layouts" in err and "radice del repo" in err


def test_all_errors_are_collected(tmp_path):
    """Gli errori di file diversi sono riportati tutti insieme, non solo il primo."""
    root = write_project(
        tmp_path,
        **{"characters/ren.yaml": "id: ren\nname: Ren\n", "props/spada.yaml": "id: spada\n"},
    )
    errors = errors_of(root)
    assert any("ren.yaml" in e for e in errors) and any("spada.yaml" in e for e in errors)


def test_yaml_syntax_error(tmp_path):
    """Un file YAML malformato è un errore che nomina il file."""
    # Indentazione sbagliata alla riga 2.
    bad = "id: aula\n  name: Aula\n"
    [err] = errors_of(write_project(tmp_path, **{"locations/aula.yaml": bad}))
    assert "aula.yaml:2:" in err and "sintassi YAML" in err


def test_missing_project_yaml(tmp_path):
    """Senza project.yaml il progetto non esiste."""
    write_project(tmp_path).joinpath("project.yaml").unlink()
    [err] = errors_of(tmp_path)
    assert "project.yaml" in err


def test_id_must_match_file_name(tmp_path):
    """L'id della scheda coincide con il nome del file, così i riferimenti sono univoci."""
    [err] = errors_of(write_project(tmp_path, **{"characters/ren.yaml": REN.replace("ren", "kai", 1)}))
    assert "ren.yaml" in err and "kai" in err


# --- riferimenti incrociati ------------------------------------------------------------


@pytest.mark.parametrize(
    "old, new, expected",
    [
        ("layout: 2-orizzontali", "layout: 9-celle", "layout"),
        ("      - id: ren", "      - id: kai", "kai"),
        ("        outfit: scuola", "        outfit: mare", "mare"),
        ("    props: [spada]", "    props: [scudo]", "scudo"),
        ("    location: aula", "    location: spiaggia", "spiaggia"),
        ("      - speaker: aiko", "      - speaker: kai", "kai"),
        ("  - cell: 2", "  - cell: 3", "cella 3"),
    ],
)
def test_cross_reference_errors(tmp_path, old, new, expected):
    """Riferimenti a schede, outfit, layout e celle inesistenti sono errori con riga."""
    root = write_project(tmp_path, **{"pages/p001.yaml": PAGE.replace(old, new)})
    errors = errors_of(root)
    assert any(expected in e and "p001.yaml:" in e for e in errors), errors


def test_outfit_required_when_character_has_outfits(tmp_path):
    """Se la scheda ha outfit, la vignetta deve dire quale: nessuna scelta implicita."""
    page = PAGE.replace("        outfit: scuola\n", "")
    [err] = errors_of(write_project(tmp_path, **{"pages/p001.yaml": page}))
    assert "outfit" in err and "p001.yaml:7:" in err


def test_outfit_on_character_without_outfits(tmp_path):
    """Un outfit indicato per un personaggio che non ne ha è un errore."""
    page = PAGE.replace("      - id: ren\n", "      - id: ren\n        outfit: scuola\n")
    [err] = errors_of(write_project(tmp_path, **{"pages/p001.yaml": page}))
    assert "ren" in err and "outfit" in err


def test_every_cell_used_exactly_once(tmp_path):
    """Celle vuote o usate due volte sono errori."""
    page = PAGE.replace("  - cell: 2", "  - cell: 1")
    errors = errors_of(write_project(tmp_path, **{"pages/p001.yaml": page}))
    assert any("cella 1" in e and "due" in e for e in errors)
    assert any("cella 2" in e and "senza vignetta" in e for e in errors)


# --- file del repo ------------------------------------------------------------------------


def test_repo_layouts():
    """I layout del repo esistono tutti e sono validi."""
    errors: list[str] = []
    layouts, _ = load_layouts(LAYOUTS, errors)
    assert errors == []
    assert {
        "splash",
        "2-orizzontali",
        "3-orizzontali",
        "4-standard",
        "grande+2-piccole",
        "5-dinamico",
    } <= set(layouts)


def test_repo_example_project():
    """Il progetto di esempio è valido: 2 personaggi, 1 oggetto, 1 luogo, 2 pagine."""
    p = load_project(REPO / "projects/esempio", LAYOUTS)
    assert (len(p.characters), len(p.props), len(p.locations), len(p.pages)) == (2, 1, 1, 2)


def test_new_project_is_valid(tmp_path):
    """`manga new` crea un progetto che passa la validazione."""
    root = tmp_path / "nuovo"
    new_project(root)
    load_project(root, LAYOUTS)
    assert (root / "props").is_dir() and (root / "locations").is_dir()


def test_new_project_refuses_existing(tmp_path):
    """`manga new` non sovrascrive un progetto esistente."""
    with pytest.raises(FileExistsError):
        new_project(tmp_path)
