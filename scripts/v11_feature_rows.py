"""Bounded-memory feature storage for development fitting.

scikit-learn's tree learners already convert feature inputs to float32. Store
that exact representation in temporary disk arrays, while all payoff labels,
normalizations and native economic calculations retain binary64 precision.
"""
from __future__ import annotations

from pathlib import Path
import re
from tempfile import TemporaryDirectory

import numpy as np


class FeatureRows:
    def __init__(self, path):
        self.path = Path(path)
        self._file = self.path.open('xb', buffering=0)
        self.width = None
        self.rows = 0

    def append(self, row):
        with np.errstate(over='raise', invalid='raise'):
            value = np.asarray(row, dtype=np.float32)
        if value.ndim != 1 or not len(value) or not np.isfinite(value).all():
            raise ValueError('A finite nonempty feature vector is required')
        if self.width is None:
            self.width = len(value)
        if len(value) != self.width:
            raise ValueError('Feature dimensions changed while streaming labels')
        value.tofile(self._file)
        self.rows += 1

    def __len__(self):
        return self.rows

    def __array__(self, dtype=None):
        if not self.rows:
            raise ValueError('Cannot fit an empty feature block')
        self._file.flush()
        expected = self.rows * self.width * np.dtype(np.float32).itemsize
        if self.path.stat().st_size != expected:
            raise ValueError('Incomplete temporary feature array')
        result = np.memmap(self.path, dtype=np.float32, mode='r',
                           shape=(self.rows, self.width))
        return result if dtype is None else np.asarray(result, dtype=dtype)

    def close(self):
        self._file.close()


class FeatureRowStore:
    """Temporary fit intermediates; immutable raw trajectory files stay intact."""
    def __init__(self, parent):
        self._temporary = TemporaryDirectory(prefix='.feature-rows-', dir=parent)
        self.root = Path(self._temporary.name)
        self.blocks = {}

    def new(self, name):
        if not re.fullmatch(r'[A-Za-z0-9_-]+', name) or name in self.blocks:
            raise ValueError('Unique safe feature-block name required')
        block = FeatureRows(self.root / (name + '.f32'))
        self.blocks[name] = block
        return block

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        for block in self.blocks.values():
            block.close()
        self._temporary.cleanup()


def native_bounded_leaf_size(rows, trees=64, minimum=8, node_limit=2_000_000):
    """A data-size-only leaf bound for the existing native forest limit.

    A binary tree with L leaves has at most 2*L-1 nodes. Smaller existing fits
    retain min_samples_leaf=8 and the same tree-building algorithm and seeds.
    """
    if rows < 1 or trees < 1 or minimum < 1 or node_limit < trees:
        raise ValueError('Positive training counts and a feasible node limit required')
    leaves = (node_limit // trees + 1) // 2
    return max(minimum, (rows + leaves - 1) // leaves)
