"""Constrained local policy. Only the analytic focus and proposed edit are discretionary."""

import os
from pathlib import Path

MODEL = "Qwen2.5-0.5B-Instruct-Q4_K_M"
SHA = "74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db"
SYSTEM = """Pick the most helpful analysis tool for a campaign manager.
A = audit capacity and cost per result
B = compare creative details and design a single edit test
C = audit funnel losses and incomplete results
D = audit experiment assignment and differences between arms
E = assess a peer benchmark
Return one letter."""


class Router:
    def __init__(self):
        from llama_cpp import Llama, LlamaGrammar

        path = Path(os.getenv("CAMPAIGN_MODEL", "model.gguf"))
        with path.open("rb") as f:
            import hashlib

            if hashlib.file_digest(f, "sha256").hexdigest() != SHA:
                raise ValueError("Expected pinned Qwen GGUF, check README")
        self.llm = Llama(
            model_path=str(path),
            n_ctx=1024,
            n_threads=4,
            n_threads_batch=4,
            seed=42,
            verbose=False,
        )
        self.grammar = LlamaGrammar.from_string("root ::= [ABCDE]", verbose=False)

    def choose(self, x):
        messages = [
            dict(role="system", content=SYSTEM),
            dict(role="user", content=x["question"]),
        ]
        res = self.llm.create_chat_completion(
            messages=messages, temperature=0, max_tokens=1, grammar=self.grammar
        )
        return dict(
            model=MODEL,
            call_id=res["id"],
            messages=messages,
            tool=res["choices"][0]["message"]["content"],
            usage=res["usage"],
        )
