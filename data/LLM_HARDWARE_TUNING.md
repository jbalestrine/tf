# MasterChief Local LLM Hardware Tuning Cheat Sheet

MasterChief runs local `.gguf` models inside an isolated `llama-cpp-python` worker (`echo/llm_worker.py`) orchestrated by `masterchief/ai/engine.py`. 

Use this guide to tune your settings based on your machine's hardware so Echo responds quickly without getting cut off mid-code.

---

## 1. Quick Settings by Hardware Tier

| Hardware Profile | Recommended GGUF Size | `ECHO_LLM_CTX` (Env Var) | Prompt Budgets (`engine.py`) | `max_tokens` (`engine.py`) | `n_threads` (`llm_worker.py`) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Low-End / CPU-Only Laptop**<br>*(8–16 GB RAM, Integrated GPU)* | **2B–4B** (`Q4_K_M`)<br>or **7B** (`Q3_K_M` / `Q4_K_M`) | `4096` | Context: `450`<br>System: `350`<br>Profile: `100`<br>Repo: `250` | Chat: `1200`<br>Code/IaC: `1536` | Physical cores only<br>*(e.g., `4` or `6`)* |
| **Mid-Range Workstation / Gaming Laptop**<br>*(16–32 GB RAM, 6–8 GB VRAM GPU)* | **7B–8B** (`Q4_K_M` / `Q5_K_M`) | `8192` | Context: `1000`<br>System: `600`<br>Profile: `200`<br>Repo: `450` | Chat: `1536`<br>Code/IaC: `2048` | Physical cores + GPU offload (`n_gpu_layers=-1`) |
| **High-End Rig / Mac Unified Memory**<br>*(32–64+ GB RAM, 12–24+ GB VRAM)* | **12B–32B** (`Q4_K_M` / `Q6_K`) | `16384`+ | Context: `1800`<br>System: `900`<br>Profile: `300`<br>Repo: `700` | Chat: `2048`<br>Code/IaC: `4096` | Physical cores + full GPU offload (`n_gpu_layers=-1`) |

---

## 2. Where Each Setting Lives in MasterChief

### A. Context Window (`ECHO_LLM_CTX`)
Controls how much total conversation + code memory `llama.cpp` allocates in RAM. Larger values use more memory and slow down CPU prompt ingestion.
* **Set via Environment Variable (No code edit needed):**
  ```powershell
  # Windows PowerShell (restart terminal/app after running)
  setx ECHO_LLM_CTX "4096"
  ```
* **Code location:** `masterchief/ai/engine.py` (`_llm_context_size()`) and `echo/llm_worker.py` (`serve()`).

### B. Prompt Token Budgets (`masterchief/ai/engine.py`)
Controls how many tokens are packed into every request before generation even starts. **High prompt tokens are the #1 cause of long startup pauses on CPU.**
* **Code location:** `masterchief/ai/engine.py` (near top constants):
  ```python
  _PROMPT_CONTEXT_TOKEN_BUDGET = 450   # Recent chat history
  _SYSTEM_PROMPT_TOKEN_BUDGET = 350    # Persona & formatting rules
  _PROFILE_PROMPT_TOKEN_BUDGET = 100   # User profile summary
  _REPO_PROMPT_TOKEN_BUDGET = 250      # Repo RAG code excerpts
  ```

### C. Output Length Limits (`masterchief/ai/engine.py`)
Prevents Echo from stopping mid-script (`finish: length`) while keeping normal chat responsive.
* **Code location:** `masterchief/ai/engine.py` (in chat/generation mode selection):
  ```python
  max_tokens = 1200 if mode == "chat" else 1536
  ```

### D. CPU Thread Count (`echo/llm_worker.py`)
On Intel and AMD CPUs, using hyperthreads/logical cores often slows down local inference due to RAM bandwidth contention. Always match **physical cores** (`total logical threads // 2`).
* **Code location:** `echo/llm_worker.py`:
  ```python
  def _llama_thread_count() -> int:
      return max(2, (os.cpu_count() or 4) // 2)
  ```

---

## 3. How to Read Your Timing Logs (Troubleshooting)

* **High `prompt` time (e.g., `60s+`):** Your prompt token budgets or repo RAG excerpts are too large for your CPU. Lower `_PROMPT_CONTEXT_TOKEN_BUDGET` and `_REPO_PROMPT_TOKEN_BUDGET` in `engine.py`.
* **High `decoding` time (e.g., `< 5 tokens/sec`):** Your `.gguf` file is too large for your RAM/CPU bandwidth. Switch to a smaller parameter count (`3B` instead of `7B`) or lower quantization (`Q3_K_M` instead of `Q4_K_M`).
* **`finish: length` in logs:** Output was cut off early. Increase `max_tokens` in `engine.py`.
* **`finish: stop` in logs:** Healthy completion!
