import os
import shutil
import sys
import tempfile
from pathlib import Path

# Bases de données et journal dans un dossier temporaire, avant tout import de l'app.
_TMP = Path(tempfile.mkdtemp(prefix="agentflow-tests-"))
os.environ.setdefault("AGENTFLOW_DB", f"sqlite:///{_TMP / 'test.db'}")
os.environ.setdefault("AGENTFLOW_CHECKPOINTS", str(_TMP / "checkpoints.db"))
os.environ.setdefault("AGENTFLOW_JOURNAL", str(_TMP / "journal.jsonl"))

RACINE_PROJET = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE_PROJET))

import pytest  # noqa: E402

NOTES = RACINE_PROJET / "workspace" / "data" / "notes_M2GL.xlsx"


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    """Copie neuve du dossier de travail : workspace/data/notes_M2GL.xlsx."""
    data = tmp_path / "workspace" / "data"
    data.mkdir(parents=True)
    shutil.copy(NOTES, data / "notes_M2GL.xlsx")
    (tmp_path / "secret.txt").write_text("hors du bac à sable", encoding="utf-8")
    return tmp_path / "workspace"
