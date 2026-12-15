"""Who a collection's replies speak for (Part M): the sign-off on any fixed text, per language.

Each knowledge-base collection is one business. Fixed text the service writes itself (the no_articles
holding reply) is signed by the collection's brand, never by another's: Taskwire's chat must never
say "Nordlight". Model drafts are signed by their prompt (prompts/draft.txt for Nordlight; Taskwire's
chat answer prompt asks for no signature). Part P makes brands per-deployment settings.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Brand:
    name: str
    sign_off: dict[str, str]  # by language: "en", "lt", "es"

    def sign(self, language: str | None) -> str:
        """The sign-off in `language`; English when it's unknown or not translated."""
        return self.sign_off.get(language or "en", self.sign_off["en"])


BRANDS = {
    "nordlight": Brand("Nordlight Home", {
        "en": "Nordlight Home support",
        "lt": "Nordlight Home klientų aptarnavimas",
        "es": "Atención al cliente de Nordlight Home",
    }),
    "taskwire": Brand("Taskwire", {"en": "Taskwire", "lt": "Taskwire", "es": "Taskwire"}),
}


def brand(collection: str) -> Brand:
    """The collection's brand. Raises KeyError for an unknown one: no fallback to another business."""
    return BRANDS[collection]
