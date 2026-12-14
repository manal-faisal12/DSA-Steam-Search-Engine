"""The shared tokenizer package: indexing and searching both use it so words always match.
"""
from .tokenizer import normalize_text, tokenize, unique_tokens

__all__ = ["normalize_text", "tokenize", "unique_tokens"]