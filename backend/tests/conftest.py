"""backend/를 import 기준으로 둔다 (서버를 backend/에서 실행하는 것과 같은 방식: `from db import ...`)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
