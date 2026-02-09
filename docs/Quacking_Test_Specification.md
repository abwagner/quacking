# TextStats - Text Analysis Library

## Specification

**Version:** 1.0
**Status:** Test Specification
**Purpose:** Minimal project for verifying VDD pipeline (per-subtask review, transcript generation)

---

## 1. Overview

### 1.1 Product Description

TextStats is a pure-Python library that computes statistics about text:

- Word, sentence, and paragraph counts
- Readability scores (Flesch-Kincaid)
- Syllable counting

### 1.2 Technical Stack

| Component | Technology |
|-----------|-----------|
| Language | Python 3.11+ |
| Testing | pytest |
| Package | Single `textstats/` package |

---

## 2. Functional Requirements

### REQ-001: Text Counting

#### Description

Count words, sentences, and paragraphs in a text string.

#### Acceptance Criteria

| ID | Criterion |
|----|-----------|
| AC-001-1 | `count_words(text)` returns integer word count |
| AC-001-2 | `count_sentences(text)` returns integer sentence count (split on `.!?`) |
| AC-001-3 | `count_paragraphs(text)` returns integer paragraph count (split on double newline) |
| AC-001-4 | All functions return 0 for empty string |
| AC-001-5 | A `TextTokenizer` class splits text into words and sentences |

#### Files Expected

- `textstats/__init__.py` - Package init exporting public API
- `textstats/tokenizer.py` - `TextTokenizer` class for splitting text
- `textstats/counter.py` - `count_words()`, `count_sentences()`, `count_paragraphs()`
- `tests/test_tokenizer.py` - Unit tests for tokenizer
- `tests/test_counter.py` - Unit tests for counting functions

---

### REQ-002: Readability Metrics

#### Description

Calculate readability scores using the Flesch-Kincaid formula. Depends on word/sentence counting from REQ-001.

#### Acceptance Criteria

| ID | Criterion |
|----|-----------|
| AC-002-1 | `count_syllables(word)` returns syllable count for an English word |
| AC-002-2 | `flesch_kincaid_grade(text)` returns grade level as a float |
| AC-002-3 | `flesch_reading_ease(text)` returns ease score as a float (0-100 scale) |
| AC-002-4 | Both readability functions raise `ValueError` for empty text |

#### Files Expected

- `textstats/syllables.py` - `count_syllables()` function
- `textstats/readability.py` - `flesch_kincaid_grade()`, `flesch_reading_ease()`
- `tests/test_syllables.py` - Unit tests for syllable counting
- `tests/test_readability.py` - Unit tests for readability metrics

---

## 3. Non-Functional Requirements

### NFR-001: Code Quality

| Requirement | Implementation |
|-------------|----------------|
| Type hints | All public functions must have type annotations |
| Docstrings | All public functions must have docstrings |
| No dependencies | Pure Python, no external packages beyond pytest for testing |
