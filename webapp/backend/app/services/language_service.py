"""Which languages transcription can actually handle (#419).

A GM can tell us what their table speaks instead of leaving it to be guessed
from the audio. That guess is what produced "Icelandic" from three seconds of
English and cost a session (#347), so an explicit answer is strictly better
evidence than any clip.

But an unrestricted free-text field would let a GM configure *exactly* the
crash we just fixed: WhisperX raises ``No default align-model for language: xx``
for anything it has no wav2vec2 aligner for, and that is a hard 500 on every
span of every session from then on. So the choice is drawn from the set the
alignment step supports, and anything outside it is refused at the API boundary
rather than discovered three hours into a recording.

The list is WhisperX's ``DEFAULT_ALIGN_MODELS_TORCH`` and
``DEFAULT_ALIGN_MODELS_HF`` as of whisperx 3.x. It is deliberately a plain
constant rather than something introspected from the server: the backend does
not import whisperx, the endpoint is remote and may be swapped, and a stale
allow-list that is too *small* merely blocks a working option, while one built
by trusting the endpoint could re-admit the failure.
"""

# ISO 639-1 → English display name, for languages WhisperX can align.
ALIGNABLE_LANGUAGES: dict[str, str] = {
    "en": "English",
    "fr": "French",
    "de": "German",
    "es": "Spanish",
    "it": "Italian",
    "ja": "Japanese",
    "zh": "Chinese",
    "nl": "Dutch",
    "uk": "Ukrainian",
    "pt": "Portuguese",
    "ar": "Arabic",
    "cs": "Czech",
    "ru": "Russian",
    "pl": "Polish",
    "hu": "Hungarian",
    "fi": "Finnish",
    "fa": "Persian",
    "el": "Greek",
    "tr": "Turkish",
    "da": "Danish",
    "he": "Hebrew",
    "vi": "Vietnamese",
    "ko": "Korean",
    "ur": "Urdu",
    "te": "Telugu",
    "hi": "Hindi",
    "ca": "Catalan",
    "ml": "Malayalam",
    "no": "Norwegian",
    "nn": "Norwegian Nynorsk",
    "sk": "Slovak",
    "sl": "Slovenian",
    "hr": "Croatian",
    "ro": "Romanian",
    "eu": "Basque",
    "gl": "Galician",
    "ka": "Georgian",
    "lv": "Latvian",
    "tl": "Tagalog",
}

# What "let the audio decide" is stored as. Not a sentinel string — the absence
# of a value — so an existing campaign keeps working untouched.
DETECT = None


def is_supported(code: str | None) -> bool:
    """True if *code* is None (detect) or a language alignment supports."""
    return code is None or code in ALIGNABLE_LANGUAGES


def normalise(code: str | None) -> str | None:
    """Return a canonical language code, or None for detect.

    Accepts the casing and region suffixes people actually type — ``EN``,
    ``en-GB``, ``en_US`` — because rejecting those would be pedantry, not
    safety. Anything genuinely unsupported still fails :func:`is_supported`.
    """
    if code is None:
        return None
    cleaned = code.strip().replace("_", "-").split("-")[0].lower()
    return cleaned or None


def display_name(code: str | None) -> str:
    """Human-readable name for a stored code."""
    if code is None:
        return "Detect automatically"
    return ALIGNABLE_LANGUAGES.get(code, code)
