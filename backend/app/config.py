"""Settings. Every value comes from the environment (or .env in development); nothing secret lives in code.

Values marked STARTING GUESS are the specification's own untested suggestions (sections 9.5, 6.2). They are
settings, not facts: tune them from measurements on real files and record the result in docs/DECISIONS.md.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ALIP_", env_file=".env", extra="ignore")

    env: Literal["dev", "test", "prod"] = "dev"
    database_url: str = "postgresql+psycopg://alip:alip@127.0.0.1:5432/alip3"
    data_dir: Path = Path("../data")

    # ---- web security ----
    allowed_origins: list[str] = ["http://localhost:5173"]
    cookie_secure: bool = False                 # must be True in prod (enforced below)
    session_hours: int = 12
    session_idle_minutes: int = 120
    login_max_failures: int = 5
    login_lock_minutes: int = 15
    password_min_length: int = 12
    rate_limit_login_per_minute: int = 10
    rate_limit_api_per_minute: int = 600
    trusted_proxy_count: int = 0                # number of reverse proxies in front (nginx = 1)

    # ---- upload limits ----
    max_upload_mb: int = 700
    max_pages_per_book: int = 6000
    max_page_megapixels: int = 80             # A3 at 300 dpi is about 17; a crafted 14,400 pt page would be 3,600

    # ---- rendering and OCR ----
    render_dpi: int = 300                       # section 9.1: render every page at 300 DPI
    ocr_engines: list[str] = ["tesseract", "paddle"]   # engine 1, engine 2 (open decision 7: chosen after testing)
    ocr_langs: str = "eng+hin+mar+guj"
    # A TYPED page (real, visible text in the file, no scan image) is read from its text layer alone: no OCR on it
    # and no comparison with OCR (user's decision of 1 December 2026, D-19). Needs "pdftext" among the engines.
    ocr_trust_typed_text: bool = True
    ocr_workers: int = 1                        # pages read side by side in the OCR stage; set to the cores given to the worker
    ocr_low_conf_word: float = 60.0             # STARTING GUESS: a word below this confidence counts as weak
    ocr_poor_page_agreement: float = 0.80       # STARTING GUESS: below this share of agreeing words = "poor page"
    ocr_box_overlap: float = 0.30               # words are aligned by position when their boxes overlap this much
    near_duplicate_threshold: float = 0.90      # STARTING GUESS from section 9.5; the user fixes the final value

    # ---- embeddings (same model as ALIP v2: bge-m3, 1024 dimensions) ----
    embedder: Literal["hashing", "bge_m3_onnx"] = "hashing"   # 'hashing' is a NON-semantic stand-in for dev/tests
    embed_model_dir: Path = Path("../models")
    # STILL A GUESS for tally pass 4, to be set from recall@5 on pairs a person confirmed. Raised from 0.60 on 2 Dec 2026
    # (D-30): on the first real file 480 of 524 proposals lay between 0.60 and 0.69 and the best were not the same paper.
    probable_threshold: float = 0.70

    # ---- language model (decision of the user, 30 Nov 2026: use the Claude API as ALIP v2 does) ----
    # When on, page text and, for hard pages, page images are sent to Anthropic. Everything it returns is a
    # suggestion that must quote the page; a person still confirms. Off = rules only.
    llm_enabled: bool = False
    anthropic_api_key: str = Field(default="", repr=False)
    llm_model: str = "claude-opus-5-5"            # the model ALIP v2 uses
    llm_max_vision_pages_per_book: int = 300      # cost guard for the third reading of hard pages
    llm_classify_pages_per_call: int = 12
    llm_max_span_pages_per_call: int = 25
    llm_max_calls_per_day: int = 3000             # a ceiling on spend: past it the model stages stop and say so
    # How hard the model thinks, per kind of task: low / medium / high / xhigh / max (user's decision of 5 December 2026:
    # accuracy first). Where a wrong value lands in the record, high; labelling a page is a simple choice made on very many
    # pages, and a doubtful label goes to the second opinion at high anyway.
    # The Message Batches API: half price, answers within 24 hours (user's decision of 5 December 2026: time does not
    # matter, the cost may not rise). Off = the calls are made live, one by one.
    llm_use_batch: bool = True
    llm_effort_read_page: str = "high"           # transcribing a page the two OCR engines could not read well
    llm_effort_classify: str = "medium"          # which part a page is
    llm_effort_extract: str = "high"             # the values of the 23 parts
    llm_effort_seizure: str = "high"             # the articles of a seizure memo
    llm_effort_review: str = "high"              # the second opinion on a label a check found something against
    # Which charge sheets the files hold, decided from all the files together (D-49, 10 December 2026). One reading for each
    # upload; made live, because every file of the upload waits for it.
    llm_effort_charge_sheets: str = "high"
    charge_sheets_digest_chars: int = 2_200_000   # the pages given to that reading, at the most (about 630,000 tokens)
    charge_sheets_wait_seconds: int = 90         # after a file is read, the wait for the next file of the same upload
    llm_effort_index: str = "high"               # placing a line of the police index among the papers
    # The seizure item check by rules R1-R9 (D-44, 7 December 2026): the user asked for Opus at high effort, for accuracy.
    llm_effort_check: str = "high"
    # Every value read once more after an upload (D-55, 12 December 2026: "apply opus high to verify ... 5 to 10 entries at a time")
    llm_effort_verify: str = "high"
    verify_rows_per_reading: int = 10            # the user, 12 December 2026: "use 10 values"
    verify_pages_per_reading: int = 12           # the pages one reading may carry: the values of neighbouring papers share a reading
    verify_after_upload: bool = True
    check_pages_per_item: int = 16               # the likeliest pages of the case sent for one article (plus their next pages)
    check_images_per_item: int = 3               # page images opened for one article (rule R8: look at the scan)
    check_chars_per_page: int = 6000             # a page longer than this is sent to this length (said so in the search record)
    # The full read (D-45, 8 December 2026): Claude reads every page of the case in parts of at most this many characters
    # (about 500,000 tokens: well inside the model's 1,000,000), once for each seizure memo, with the part kept in the
    # prompt cache so that the second and later memos read it at a twentieth of the price. The calls are made live, one
    # after another, for that reason (a batch cannot keep the cache warm).
    check_part_chars: int = 1_800_000
    llm_effort_locate: str = "high"
    check_articles_per_reading: int = 5          # articles of one memo asked about in one reading of a part (user, 8 Dec 2026: 5, so that each gets full attention)
    check_pages_gathered: int = 90               # pages ALIP gathers for one article by its loose rules (D-46); articles read together share theirs
    check_pages_per_article: int = 40            # pages sent for one article in the second reading (its places and the page after each)

    # ---- Ask ALIP and the /mcp connector (decision D-38, 6 December 2026) ----
    # Ask ALIP uses the same key as the model stages. It is on by itself when a key is set; ALIP_ASSISTANT_ENABLED=false
    # switches the page's chat off (the /mcp connector needs no key: the assistant that connects does its own thinking).
    assistant_enabled: bool = True
    assistant_model: str = ""                     # empty = llm_model (claude-opus-5-5), as v2's ASSISTANT_MODEL
    assistant_max_steps: int = 150                # rounds of record lookups in one answer at the most
    assistant_max_seconds: int = 1800             # one answer at the most; then it answers from what it has read
    assistant_max_continuations: int = 6          # an answer longer than one reply is continued this many times at the most

    # ---- worker ----
    worker_poll_seconds: float = 2.0
    worker_stale_minutes: int = 10

    # ---- first administrator (used once by `python -m app.cli create-admin`) ----
    bootstrap_admin_username: str = ""
    bootstrap_admin_password: str = Field(default="", repr=False)
    bootstrap_admin_must_change: bool = True

    @model_validator(mode="after")
    def _production_must_be_safe(self) -> Settings:
        if self.env == "prod":
            problems = []
            if not self.cookie_secure:
                problems.append("ALIP_COOKIE_SECURE must be true")
            if any(o.startswith("http://") or o == "*" for o in self.allowed_origins):
                problems.append("ALIP_ALLOWED_ORIGINS must be https origins, never '*'")
            if ":alip@" in self.database_url:
                problems.append("ALIP_DATABASE_URL still uses the development password")
            if self.llm_enabled and not self.anthropic_api_key:
                problems.append("ALIP_LLM_ENABLED is true but ALIP_ANTHROPIC_API_KEY is empty")
            if problems:
                raise ValueError("unsafe production settings: " + "; ".join(problems))
        return self

    @property
    def originals_dir(self) -> Path:
        return self.data_dir / "originals"

    @property
    def page_images_dir(self) -> Path:
        return self.data_dir / "page_images"

    @property
    def ocr_dir(self) -> Path:
        return self.data_dir / "ocr"

    @property
    def exports_dir(self) -> Path:
        return self.data_dir / "exports"


@lru_cache
def get_settings() -> Settings:
    return Settings()
