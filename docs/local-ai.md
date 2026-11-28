# Local drafting runtime

The GitHub repository contains the prompts, response checks and n8n workflow. For the Apple Silicon setup used at FHB, run the installer below from the checkout after restoring the system. The model is approximately 1.1 GB. The installer verifies both downloads before placing them into the recovered runtime.

```sh
python3 -B scripts/install_model.py "$HOME/FHB-recovered/runtime-state"
```

Open **Start local AI.command**, then use **Draft from playbooks** from the restored operations desk. The model listens on loopback at port 5796. Reconnecting Leo is independent of drafting from the restored playbook.

The pinned versions are llama.cpp build b12823 and Qwen2.5-1.5B-Instruct-GGUF Q4_K_M. Other operating systems can supply a compatible llama-server binary, its libraries, and the same model in runtime-state/local-ai/bin and runtime-state/local-ai/model. [llama.cpp release](https://github.com/ggml-org/llama.cpp/releases/tag/b12823) · [Model source](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/tree/91cad51170dc346986eccefdc2dd33a9da36ead9)
