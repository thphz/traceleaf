import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017/traceleaf?replicaSet=rs0")
DB_NAME = os.getenv("DB_NAME", "traceleaf")
RANDOM_SEED = int(os.getenv("RANDOM_SEED", "42"))
BUDGET_LIMIT_USD = float(os.getenv("BUDGET_LIMIT_USD", "5.0"))
ALERT_THRESHOLDS = tuple(float(x) for x in os.getenv("ALERT_THRESHOLDS", "0.5,0.8,1.0").split(","))
CIRCUIT_BREAKER_MAX_SPANS = int(os.getenv("CIRCUIT_BREAKER_MAX_SPANS", "50"))
JUDGE_SAMPLE_RATE = float(os.getenv("JUDGE_SAMPLE_RATE", "0.10"))
NLI_MODEL_NAME = os.getenv("NLI_MODEL_NAME", "mock-nli-v1")
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "")
ENABLE_EXTERNAL_EVAL = os.getenv("ENABLE_EXTERNAL_EVAL", "false").lower() in ("true", "1", "yes")
EXTERNAL_EVAL_MAX_CALLS = 3
EXTERNAL_EVAL_WINDOW_S = 60.0
