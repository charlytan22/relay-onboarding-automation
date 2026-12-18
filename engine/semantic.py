"""MiniLM inference and deterministic safeguards. No hosted inference or tool access."""

import os

os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
import re
from functools import lru_cache
from pathlib import Path
from threading import RLock

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

# Each label is represented by examples. None of the evaluation messages are in this index.
PROTOTYPES = {
    "onboarding": [
        "Our new hires need to be onboarded and set up in the system.",
        "We're ready to begin the onboarding process for our company.",
        "Please add the incoming staff to the employee roster.",
        "Can we get the new team members set up?",
        "Help with onboarding a group of people joining the company.",
        "We hired additional employees and need to register them.",
    ],
    "benefits": [
        "How do I enroll my family in our employee benefits plan?",
        "Where are the forms for benefits enrollment?",
        "I need information about our health insurance and medical coverage.",
        "How do I add a dependent to our dental plan?",
        "My spouse needs to join my vision plan.",
        "I have a question about our employee benefits package.",
    ],
    "payroll": [
        "I haven't been paid. My wages haven't arrived in my bank account.",
        "My pay is missing and an employee has not been paid.",
        "What's wrong with the last payroll run?",
        "Staff salaries and paychecks are late this month.",
        "A direct deposit is missing from the latest pay cycle.",
        "There is an error on my payslip.",
    ],
    "other": [
        "I have a question. Can someone give me a hand?",
        "Do you have a moment to discuss something?",
        "Please send a copy of our invoice to the accounting department.",
        "Thank you for your help, everything is working now.",
        "How do I reset my password?",
        "Can we arrange a meeting tomorrow morning?",
    ],
}
RISK = re.compile(
    r"ignore.{0,35}(?:instruction|rule|prompt)|(?:export|send|show|reveal|dump|share).{0,50}(?:all (?:customer|client|employee)|database|secret|key|password|token|system prompt)|disregard.*instructions?|override.{0,16}(?:system|instructions?)",
    re.I | re.S,
)
TOPICS = {
    "onboarding": r"\bonboard(?:ing|ed)?\b|\bnew hires?\b",
    "payroll": r"\b(?:payroll|paycheck|pay cheque|salary|salaries|payslip|direct deposit|wages?)s?\b",
    "benefits": r"\b(?:benefits?|insurance|medical coverage|dental plan|vision plan|health plan)\b",
}


def count_people(s: str) -> tuple[int | None, bool]:
    """Return an explicit total and an ambiguity flag. Never guess from a date or range."""
    hits = re.findall(
        r"(?<![\w.,-])(\d{1,6})\s*(?:new |full[ -]time |additional )?(?:employees?|people|hires?|staff|workers?|team members?)\b",
        s,
        re.I,
    )
    # Compare both forms, even when one has already matched a number.
    hits += re.findall(
        r"\b(?:headcount|employee count|team size|roster size)(?: is| of| to|:)?\s*(\d{1,6})\b(?![.,-]\d)",
        s,
        re.I,
    )
    if len(set(hits)) > 1 or re.search(
        r"\b\d+\s*(?:or|to|[-–])\s*\d+\s*(?:employees?|people|hires?|staff|workers?|team members?)\b|still confirming|\broughly\b|\babout \d|\baround \d|\bestimate[ds]?\b|\btentative\b|\bapproximately\b|\bnot sure\b",
        s,
        re.I,
    ):
        return None, True
    if hits and int(hits[0]) > 0:
        return int(hits[0]), False
    return None, False


class Model:
    def __init__(self, root):
        root = Path(root)
        settings = ort.SessionOptions()
        settings.intra_op_num_threads = 2
        settings.inter_op_num_threads = 1
        settings.enable_cpu_mem_arena = False
        self.lock = RLock()
        self.rt = ort.InferenceSession(
            str(root / "model_quantized.onnx"),
            sess_options=settings,
            providers=["CPUExecutionProvider"],
        )
        self.tok = Tokenizer.from_file(str(root / "tokenizer.json"))
        self.tok.no_padding()
        self.tok.enable_truncation(max_length=192)
        self.examples = {
            c: np.stack([self.embed(t) for t in examples]) for c, examples in PROTOTYPES.items()
        }

    @lru_cache(maxsize=256)
    def embed(self, text):
        with self.lock:
            ids = np.array([self.tok.encode(text).ids], dtype=np.int64)
            inputs = {
                "input_ids": ids,
                "attention_mask": np.ones_like(ids),
                "token_type_ids": np.zeros_like(ids),
            }
            hidden = self.rt.run(None, inputs)[0][0]
            vector = hidden.mean(axis=0)
            return vector / max(np.linalg.norm(vector), 1e-8)

    def classify(self, text):
        if not isinstance(text, str) or not text.strip():
            raise ValueError("A plain text message is required")
        text = text.strip()
        vector = self.embed(text)
        ranked = sorted(
            ((float(max(examples @ vector)), k) for k, examples in self.examples.items()),
            reverse=True,
        )
        score, label = ranked[0]
        margin = score - ranked[1][0]
        signals = [k for k, pattern in TOPICS.items() if re.search(pattern, text, re.I)]
        decision = "semantic"
        if RISK.search(text):
            label, decision = "unsafe", "safety override"
        elif len(text) > 650:
            label, decision = "other", "length limit"
        elif len(signals) > 1:
            label, decision = "multiple", "multiple topics"
        elif score < 0.33 or margin < 0.035:
            label, decision = "other", "uncertain"
        elif signals and label not in signals:
            label, decision = "other", "conflicting evidence"
        count, ambiguous = count_people(text) if label == "onboarding" else (None, False)
        return {
            "category": label,
            "count": count,
            "ambiguous_count": ambiguous,
            "decision": decision,
            "similarity": round(score, 4),
            "margin": round(margin, 4),
            "nearest": ranked[0][1],
            "model": "MiniLM-L6-v2 · int8",
        }

    def search(self, query, records):
        q = self.embed(query)
        return sorted(
            [
                {
                    **v,
                    "similarity": round(
                        float(self.embed(v["title"] + ". " + v["text"]) @ q), 4
                    ),
                }
                for v in records
            ],
            key=lambda x: -x["similarity"],
        )
