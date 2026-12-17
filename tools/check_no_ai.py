"""Repository check: fail if AI, LLM, ML, embedding or vector-search functionality is present.

Usage:  python tools/check_no_ai.py [repository_root]
Exit code 0 = clean, 1 = findings (printed one per line).

The rules are deliberately specific so ordinary words such as "model" (SQLAlchemy ORM models
live in app/models) are never flagged; only machine-learning usage patterns are.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path

PROHIBITED_PACKAGES = (
    "openai",
    "anthropic",
    "google-generativeai",
    "google-genai",
    "vertexai",
    "transformers",
    "torch",
    "torchvision",
    "tensorflow",
    "tensorflow-cpu",
    "keras",
    "scikit-learn",
    "sklearn",
    "langchain",
    "langchain-core",
    "langchain-community",
    "llama-index",
    "llama_index",
    "llama-cpp-python",
    "semantic-kernel",
    "chromadb",
    "faiss",
    "faiss-cpu",
    "faiss-gpu",
    "sentence-transformers",
    "huggingface-hub",
    "huggingface_hub",
    "pinecone",
    "pinecone-client",
    "weaviate-client",
    "qdrant-client",
    "pymilvus",
    "pgvector",
    "lancedb",
    "cohere",
    "mistralai",
    "groq",
    "ollama",
    "litellm",
    "autogen",
    "crewai",
    "haystack-ai",
    "spacy",
    "gensim",
    "xgboost",
    "lightgbm",
    "catboost",
    "onnxruntime",
    "jax",
    "fastembed",
    "instructor",
    "guidance",
    "dspy-ai",
    "tiktoken",
    "azure-ai-openai",
    "azure-ai-inference",
    "@azure/openai",
    "@anthropic-ai/sdk",
    "@google/generative-ai",
    "@huggingface/inference",
    "@xenova/transformers",
    "@tensorflow/tfjs",
    "ml5",
    "brain.js",
)

PYTHON_IMPORT = re.compile(
    r"^\s*(?:from|import)\s+(openai|anthropic|transformers|torch|tensorflow|keras|sklearn|"
    r"langchain\w*|llama_index|semantic_kernel|chromadb|faiss|sentence_transformers|"
    r"huggingface_hub|pinecone|weaviate|qdrant_client|pymilvus|pgvector|lancedb|cohere|"
    r"mistralai|ollama|litellm|google\.generativeai|vertexai|spacy|gensim|xgboost|lightgbm|"
    r"catboost|onnxruntime|tiktoken|fastembed)\b",
    re.MULTILINE,
)
JS_IMPORT = re.compile(
    r"""(?:require\(|from\s+|import\s+)["'](openai|@anthropic-ai/sdk|@google/generative-ai|"""
    r"""@huggingface/[\w-]+|@xenova/transformers|@tensorflow/tfjs[\w-]*|langchain[\w/-]*|"""
    r"""ml5|brain\.js|onnxruntime-web)["']"""
)
ENDPOINTS = re.compile(
    r"(api\.openai\.com|openai\.azure\.com|api\.anthropic\.com|"
    r"generativelanguage\.googleapis\.com|aiplatform\.googleapis\.com|api-inference\.huggingface\.co|"
    r"huggingface\.co/(?:models|api)|api\.cohere\.(?:ai|com)|api\.mistral\.ai|api\.groq\.com|"
    r"models\.inference\.ai\.azure\.com|models\.github\.ai|api\.together\.xyz|"
    r"api\.perplexity\.ai|localhost:11434)",
    re.IGNORECASE,
)
KEY_VARIABLES = re.compile(
    r"\b(OPENAI_API_KEY|OPENAI_BASE_URL|AZURE_OPENAI_\w+|ANTHROPIC_API_KEY|GEMINI_API_KEY|"
    r"GOOGLE_API_KEY|HF_TOKEN|HUGGINGFACEHUB_API_TOKEN|HUGGING_FACE_HUB_TOKEN|COHERE_API_KEY|"
    r"MISTRAL_API_KEY|GROQ_API_KEY|PINECONE_API_KEY|LANGCHAIN_API_KEY|OLLAMA_HOST|"
    r"GITHUB_MODELS_\w+|LLM_API_KEY|AI_API_KEY)\b"
)
FEATURE_FLAGS = re.compile(
    r"\b(ENABLE_AI|AI_ENABLED|USE_AI|AI_FEATURES?|LLM_ENABLED|ENABLE_LLM|USE_LLM|"
    r"ENABLE_EMBEDDINGS|SEMANTIC_SEARCH_ENABLED|ENABLE_SEMANTIC_SEARCH|VECTOR_SEARCH_ENABLED|"
    r"ENABLE_VECTOR_SEARCH|COPILOT_ENABLED)\b",
    re.IGNORECASE,
)
ML_USAGE = re.compile(
    r"(\.from_pretrained\(|hf_hub_download\(|snapshot_download\(|pipeline\(\s*[\"']"
    r"(?:text-generation|text2text-generation|feature-extraction|sentiment-analysis|"
    r"zero-shot-classification|summarization)|\.embed_(?:query|documents)\(|"
    r"\bembeddings\.create\(|chat\.completions\.create\(|messages\.create\(\s*model\s*=|"
    r"\.predict_proba\(|\bSentenceTransformer\(|\bAutoModel\w*\b|\bVectorStore\w*\b)"
)
MODEL_FILE_SUFFIXES = (
    ".onnx",
    ".pt",
    ".pth",
    ".safetensors",
    ".gguf",
    ".ggml",
    ".h5",
    ".keras",
    ".ckpt",
    ".tflite",
    ".mlmodel",
    ".pb",
    ".joblib",
    ".faiss",
    ".npy",
    ".bin",
)
SCANNED_SUFFIXES = (
    ".py",
    ".js",
    ".mjs",
    ".cjs",
    ".ts",
    ".html",
    ".jinja",
    ".toml",
    ".ini",
    ".cfg",
    ".txt",
    ".json",
    ".yaml",
    ".yml",
    ".env",
    ".example",
    ".ps1",
    ".sh",
    ".bat",
    ".cmd",
    ".lock",
)
SCANNED_NAMES = (
    "Dockerfile",
    "Containerfile",
    "docker-compose.yml",
    "compose.yaml",
    "Pipfile",
    "Pipfile.lock",
    "poetry.lock",
    "uv.lock",
    ".env",
    ".env.example",
)
EXCLUDED_DIRS = {
    ".venv",
    "venv",
    ".git",
    "node_modules",
    "__pycache__",
    ".mypy_cache",
    ".ruff_cache",
    ".pytest_cache",
    "backups",
    "logs",
    "daily_tracker.egg-info",
    "htmlcov",
    ".playwright",
}
# Narrow allowlist: files that explain or enforce the prohibition.
ALLOWLIST = {
    "tools/check_no_ai.py",
    "tests/unit/test_exports_settings_ai.py",
    "docs/security.md",
    "docs/requirements-analysis.md",
    "docs/future-roadmap.md",
    "docs/open-source-dependencies.md",
    "README.md",
}
# Third-party minified bundles are scanned only for network endpoints and key variables.
VENDOR_PREFIX = "app/static/vendor/"
REQUIREMENT_FILES = re.compile(
    r"(requirements[\w.-]*\.txt|pyproject\.toml|package\.json|"
    r"[\w.-]*\.lock|Pipfile)$"
)


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    rule: str
    text: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line}: [{self.rule}] {self.text}"


def _dependency_names(text: str, path: str) -> list[tuple[int, str]]:
    names: list[tuple[int, str]] = []
    for number, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip().strip(",").strip('"').strip("'")
        if not stripped or stripped.startswith("#"):
            continue
        if path.endswith("package.json"):
            match = re.match(r'"?(@?[\w./-]+)"?\s*:', line.strip())
            if match:
                names.append((number, match.group(1).lower()))
            continue
        match = re.match(r"([A-Za-z0-9_.@/-]+)\s*(?:\[.*\])?\s*(?:[=<>!~;@ ]|$)", stripped)
        if match:
            names.append((number, match.group(1).lower().replace("_", "-")))
    return names


def scan_text(relative: str, text: str) -> list[Finding]:
    findings: list[Finding] = []
    vendor = relative.startswith(VENDOR_PREFIX)
    lines = text.splitlines()

    def line_of(offset: int) -> int:
        return text.count("\n", 0, offset) + 1

    rules: list[tuple[str, re.Pattern[str]]] = [
        ("llm-endpoint", ENDPOINTS),
        ("ai-key-variable", KEY_VARIABLES),
    ]
    if not vendor:
        rules += [("ai-feature-flag", FEATURE_FLAGS), ("ml-usage", ML_USAGE)]
        if relative.endswith(".py"):
            rules.append(("ai-import", PYTHON_IMPORT))
        if relative.endswith((".js", ".mjs", ".cjs", ".ts", ".html")):
            rules.append(("ai-import", JS_IMPORT))
    for rule, pattern in rules:
        for match in pattern.finditer(text):
            number = line_of(match.start())
            findings.append(Finding(relative, number, rule, lines[number - 1].strip()[:160]))
    if REQUIREMENT_FILES.search(relative):
        prohibited = {name.lower().replace("_", "-") for name in PROHIBITED_PACKAGES}
        for number, name in _dependency_names(text, relative):
            if name in prohibited:
                findings.append(Finding(relative, number, "ai-dependency", name))
    return findings


def scan(root: Path) -> list[Finding]:
    findings: list[Finding] = []
    for path in sorted(root.rglob("*")):
        if any(part in EXCLUDED_DIRS for part in path.relative_to(root).parts):
            continue
        if not path.is_file():
            continue
        relative = path.relative_to(root).as_posix()
        if relative in ALLOWLIST:
            continue
        if path.suffix.lower() in MODEL_FILE_SUFFIXES and not relative.endswith(".db"):
            if not (path.suffix.lower() == ".bin" and relative.startswith(VENDOR_PREFIX)):
                findings.append(Finding(relative, 0, "model-file", path.name))
            continue
        if path.suffix.lower() not in SCANNED_SUFFIXES and path.name not in SCANNED_NAMES:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        findings.extend(scan_text(relative, text))
    return findings


def main(argv: list[str]) -> int:
    root = Path(argv[1]).resolve() if len(argv) > 1 else Path(__file__).resolve().parents[1]
    findings = scan(root)
    for finding in findings:
        print(finding)
    if findings:
        print(f"AI-prohibition check FAILED: {len(findings)} finding(s).")
        return 1
    print("AI-prohibition check passed: no AI, LLM, ML, embedding or vector-search usage found.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
