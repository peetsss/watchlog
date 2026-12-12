from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]


def load_migration(revision: str) -> ModuleType:
    path = ROOT / "alembic" / "versions" / f"{revision}.py"
    spec = spec_from_file_location(f"tests_migration_{revision}", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load migration {revision}")
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
