"""The ``text`` generator: free text from a template grammar (pool mode arrives with AI pools)."""

from __future__ import annotations

from synthgen.generators.base import Generator, GeneratorError, fit, register
from synthgen.text.templates import GRAMMARS, expand


@register("text")
class Text(Generator):
    def __init__(self, params, column, env):
        super().__init__(params, column, env)
        mode = params.get("mode", "template")
        self.pool_items: list[str] | None = None
        if mode == "pool":
            self._init_pool(params, column, env)
            return
        name = params.get("template", "generic")
        available = {**GRAMMARS, **env.grammars}
        if name not in available:
            raise GeneratorError(
                f"unknown text template {name!r}; available: {', '.join(sorted(available))}"
            )
        self.grammar = available[name]

    def _init_pool(self, params, column, env) -> None:
        name = params.get("pool")
        pool = env.pools.get(name)
        if pool is None:
            raise GeneratorError(f"text pool {name!r} is not loaded (is it approved?)")
        limit = column.length if column.length and column.length > 0 else None
        items = [i for i in pool.items if limit is None or len(i) <= limit]
        if not items:
            raise GeneratorError(f"no item of pool {name!r} fits {column.name} (length {limit})")
        self.pool_items = items

    def generate(self, rng, index, row):
        if self.pool_items is not None:
            return rng.choice(self.pool_items)
        text = expand(self.grammar, rng)
        return fit(text[:1].upper() + text[1:], self.column)
