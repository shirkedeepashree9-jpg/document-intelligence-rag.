"""Model identity shared by ingestion and local embedding generation."""

MODEL_ID = "sentence-transformers/all-MiniLM-L6-v2"
MODEL_REVISION = "e9a7bebe3474e74e8193da1a05abb5b5291dcb6a"
TOKENIZER_SHA256 = (
    "be50c3628f2bf5bb5e3a7f17b1f74611"
    "b2561a3a27eeab05e5aa30f411572037"
)
WEIGHTS_SHA256 = "53aa51172d142c89d9012cce15ae4d6cc0ca6895895114379cacb4fab128d9db"
MODEL_INPUT_LIMIT = 256
SPECIAL_TOKENS = 2
DIMENSION = 384
DEFAULT_CHUNK_SIZE = MODEL_INPUT_LIMIT - SPECIAL_TOKENS
