# Third-party notices

Dependencies, container images, and model artifacts retain their own licenses. Package metadata and upstream notices govern the corresponding distributions.

| Component | Phase | Upstream license |
| --- | --- | --- |
| FastAPI, Pydantic, Uvicorn | Backend | [FastAPI MIT](https://github.com/fastapi/fastapi/blob/master/LICENSE), [Pydantic MIT](https://github.com/pydantic/pydantic/blob/main/LICENSE), [Uvicorn BSD-3-Clause](https://github.com/Kludex/uvicorn/blob/main/LICENSE.md) |
| Pytest and HTTPX | Backend tests | [Pytest MIT](https://github.com/pytest-dev/pytest/blob/main/LICENSE), [HTTPX BSD-3-Clause](https://github.com/encode/httpx/blob/master/LICENSE.md) |
| PyJWT and python-multipart | REST authentication and uploads | [PyJWT MIT](https://github.com/jpadilla/pyjwt/blob/master/LICENSE), [python-multipart Apache-2.0](https://github.com/Kludex/python-multipart/blob/main/LICENSE.txt) |
| ReportLab and pypdf | Corpus generation, ingestion, and tests | [ReportLab BSD](https://pypi.org/project/reportlab/4.4.10/), [pypdf BSD-3-Clause](https://pypi.org/project/pypdf/6.21.4/) |
| Hugging Face Tokenizers and all-MiniLM-L6-v2 tokenizer data | Ingestion token counting | [Tokenizers Apache-2.0](https://github.com/huggingface/tokenizers/blob/main/LICENSE), [MiniLM model card and license](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2) |
| MS MARCO MiniLM L2 and Qwen2.5-Coder 1.5B | Optional local reranking and rewriting models | [MS MARCO MiniLM Apache-2.0](https://huggingface.co/cross-encoder/ms-marco-MiniLM-L2-v2), [Qwen2.5-Coder Apache-2.0](https://huggingface.co/Qwen/Qwen2.5-Coder-1.5B-Instruct) |
| Qwen2.5 1.5B | Default local answer model | [Qwen2.5 Apache-2.0](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct), [Ollama build](https://ollama.com/library/qwen2.5:1.5b) |
| React, Vite, TypeScript | Frontend | [React MIT](https://github.com/facebook/react/blob/main/LICENSE), [Vite MIT](https://github.com/vitejs/vite/blob/main/LICENSE), [TypeScript Apache-2.0](https://github.com/microsoft/TypeScript/blob/main/LICENSE.txt) |
| Tailwind CSS, Playwright, axe-core | Frontend styling and local verification | [Tailwind MIT](https://github.com/tailwindlabs/tailwindcss/blob/main/LICENSE), [Playwright Apache-2.0](https://github.com/microsoft/playwright/blob/main/LICENSE), [axe-core MPL-2.0](https://github.com/dequelabs/axe-core/blob/develop/LICENSE) |
| Qdrant and Ollama | Vector storage and host inference | [Qdrant Apache-2.0](https://github.com/qdrant/qdrant/blob/master/LICENSE), [Ollama MIT](https://github.com/ollama/ollama/blob/main/LICENSE) |
| SQLite and Sentence Transformers | Metadata and embeddings | [SQLite public domain](https://www.sqlite.org/copyright.html), [Sentence Transformers Apache-2.0](https://github.com/huggingface/sentence-transformers/blob/main/LICENSE) |
| Nginx and Prometheus | Local HTTP proxy and monitoring | [Nginx BSD-2-Clause](https://nginx.org/LICENSE), [Prometheus Apache-2.0](https://github.com/prometheus/prometheus/blob/main/LICENSE), [Prometheus Python client Apache-2.0 and BSD-2-Clause](https://github.com/prometheus/client_python/blob/master/LICENSE) |
| Ruff, Gitleaks and OSV-Scanner | CI checks | [Ruff MIT](https://github.com/astral-sh/ruff/blob/main/LICENSE), [Gitleaks MIT](https://github.com/gitleaks/gitleaks/blob/master/LICENSE), [OSV-Scanner Apache-2.0](https://github.com/google/osv-scanner/blob/main/LICENSE) |
| PyTorch and Transformers | Local model execution | [PyTorch BSD-3-Clause](https://github.com/pytorch/pytorch/blob/main/LICENSE), [Transformers Apache-2.0](https://github.com/huggingface/transformers/blob/main/LICENSE) |

The project ships an original synthetic corpus, evaluation labels, and example outputs. Model references are separate from model artifacts. The BM25 scorer is implemented in this repository. The banner image and its generation prompt are documented in the [frontend guide](docs/FRONTEND.md#original-visual-asset). The dependency lockfiles record resolved versions. Consult package and image notices when redistributing those artifacts.
