"""Opt-in feedback dataset capture and QLoRA adapter training CLI."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import threading
from pathlib import Path
from typing import Any


class TrainingDataset:
    def __init__(self, path: str | Path = "data/training_dataset.jsonl"):
        self.path = Path(path).resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def append(
        self,
        user_text: str,
        assistant_text: str,
        *,
        approved: bool = False,
        rating: int | None = None,
        correction: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> bool:
        if not (approved or correction or (rating is not None and rating >= 4)):
            return False
        if not user_text.strip() or not (correction or assistant_text).strip():
            return False
        messages = [{"role": "user", "content": user_text}]
        answer = correction or assistant_text
        messages.append({"role": "assistant", "content": answer})
        record = {"messages": messages, "metadata": metadata or {}}
        with self._lock, self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        return True


def _read_dataset(path: Path) -> list[dict[str, Any]]:
    examples = []
    with path.open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                example = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSONL at line {line_number}: {exc}") from exc
            messages = example.get("messages")
            if not isinstance(messages, list) or not any(m.get("role") == "assistant" for m in messages if isinstance(m, dict)):
                raise ValueError(f"Training example at line {line_number} must contain user and assistant messages.")
            examples.append(example)
    return examples


def train_adapter(
    base_model: str,
    dataset_path: str | Path,
    output_dir: str | Path,
    minimum_examples: int = 50,
    epochs: int = 1,
) -> Path:
    examples = _read_dataset(Path(dataset_path))
    if len(examples) < minimum_examples:
        raise ValueError(f"Need at least {minimum_examples} approved examples; found {len(examples)}.")

    try:
        import torch
        from datasets import Dataset
        from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
        from transformers import (
            AutoModelForCausalLM,
            AutoTokenizer,
            BitsAndBytesConfig,
            DataCollatorForLanguageModeling,
            Trainer,
            TrainingArguments,
        )
    except ImportError as exc:
        raise RuntimeError("Training requires `pip install masterchief[train]` and a CUDA-capable bitsandbytes setup.") from exc

    if not torch.cuda.is_available():
        raise RuntimeError("QLoRA training requires a CUDA-enabled PyTorch device.")
    tokenizer = AutoTokenizer.from_pretrained(base_model, use_fast=True)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token
    quantization = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_compute_dtype=torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16,
        bnb_4bit_use_double_quant=True,
    )
    model = AutoModelForCausalLM.from_pretrained(
        base_model,
        quantization_config=quantization,
        device_map="auto",
    )
    model = prepare_model_for_kbit_training(model)
    model = get_peft_model(
        model,
        LoraConfig(
            r=16,
            lora_alpha=32,
            lora_dropout=0.05,
            target_modules=["q_proj", "k_proj", "v_proj", "o_proj"],
            task_type="CAUSAL_LM",
        ),
    )

    def render(example: dict[str, Any]) -> dict[str, Any]:
        text = "\n".join(
            f"<|im_start|>{message['role']}\n{message['content']}<|im_end|>"
            for message in example["messages"]
        )
        return tokenizer(text, truncation=True, max_length=2048)

    raw_dataset = Dataset.from_list(examples)
    dataset = raw_dataset.map(render, remove_columns=raw_dataset.column_names)
    output = Path(output_dir).resolve()
    output.mkdir(parents=True, exist_ok=True)
    trainer = Trainer(
        model=model,
        args=TrainingArguments(
            output_dir=str(output / "checkpoints"),
            num_train_epochs=epochs,
            per_device_train_batch_size=1,
            gradient_accumulation_steps=8,
            gradient_checkpointing=True,
            learning_rate=2e-4,
            logging_steps=10,
            save_strategy="epoch",
            report_to=[],
        ),
        train_dataset=dataset,
        data_collator=DataCollatorForLanguageModeling(tokenizer, mlm=False),
    )
    trainer.train()
    adapter_path = output / "adapter"
    trainer.model.save_pretrained(adapter_path)
    tokenizer.save_pretrained(adapter_path)
    return adapter_path


def convert_adapter_to_gguf(
    base_model: str,
    adapter_path: str | Path,
    output_path: str | Path,
    converter: str | Path | None = None,
) -> None:
    script = str(converter or os.environ.get("LLAMA_CPP_CONVERT_LORA", ""))
    if not script or not Path(script).is_file():
        raise RuntimeError("Set LLAMA_CPP_CONVERT_LORA to llama.cpp's convert_lora_to_gguf.py.")
    subprocess.run(
        [
            os.environ.get("PYTHON", os.sys.executable),
            script,
            "--base",
            base_model,
            "--outfile",
            str(Path(output_path).resolve()),
            "--outtype",
            "f16",
            str(Path(adapter_path).resolve()),
        ],
        check=True,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Fine-tune a local Mistral-family model from approved Echo feedback.")
    parser.add_argument("--dataset", default="data/training_dataset.jsonl")
    parser.add_argument("--base-model", required=True, help="Local or Hugging Face Transformers base model, not a GGUF file.")
    parser.add_argument("--output", default="models/echo-adapter")
    parser.add_argument("--min-examples", type=int, default=50)
    parser.add_argument("--epochs", type=int, default=1)
    parser.add_argument("--gguf-output")
    parser.add_argument("--converter", help="Path to llama.cpp convert_lora_to_gguf.py")
    args = parser.parse_args()
    adapter = train_adapter(
        args.base_model, args.dataset, args.output, args.min_examples, args.epochs
    )
    print(f"Adapter saved: {adapter}")
    if args.gguf_output:
        convert_adapter_to_gguf(args.base_model, adapter, args.gguf_output, args.converter)
        print(f"GGUF saved: {Path(args.gguf_output).resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
