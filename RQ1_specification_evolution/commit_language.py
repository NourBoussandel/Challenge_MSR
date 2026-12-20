"""Rule-based detection of the language of a commit message (English or not).

No external dependency. A message is classified from the text left once the
technical tokens are removed (conventional-commit prefix, URLs, paths, code
spans, identifiers, trailers such as Co-authored-by):

  1. script   letters of a non-Latin script (CJK, Hangul, Cyrillic, Arabic,
              Thai, Devanagari, Hebrew, Greek...) -> not English
  2. letters  letters specific to Vietnamese or Turkish -> not English
  3. endings  Iberian word endings (-ção, -ções, -ción, -ciones, and the unaccented
              Portuguese -cao, -coes, absent from English) or ñ -> not English
  4. words    function words and common development verbs/nouns ("de", "los",
              "und", "pour", "atualizar", "agregar"...) of another language
              outnumber English function words -> not English
  5. default  English (short, technical or ambiguous messages)

language_of(message) returns "en" or a short code of the evidence found,
e.g. "non-latin", "vi", "es".
"""

from __future__ import annotations

import re

NON_LATIN = re.compile(
    r"[Ͱ-ϿЀ-ӿ֐-׿؀-ۿऀ-ॿ฀-๿"
    r"぀-ヿ㐀-䶿一-鿿가-힯豈-﫿]")
VIETNAMESE = re.compile(r"[ăâđêôơưạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹ]", re.I)
TURKISH = re.compile(r"[ğışĞİŞ]")

STOPWORDS = {
    "en": {"the", "a", "an", "and", "or", "of", "to", "in", "on", "for", "with", "from", "by",
           "is", "are", "was", "be", "it", "this", "that", "as", "at", "into", "not", "no",
           "all", "when", "after", "before", "so", "if", "now", "only", "new", "add", "fix",
           "update", "remove", "use", "make", "set", "move", "test", "tests", "should",
           "non", "die", "can", "do", "per", "via", "up", "out", "its", "our", "has", "have"},
    "es": {"el", "la", "los", "las", "de", "del", "y", "en", "con", "para", "por", "que", "una",
           "un", "se", "al", "lo", "como", "pero", "más", "este", "esta", "arreglo", "arreglos",
           "agregar", "agregado", "nuevo", "nueva", "cambios", "cambio", "actualizar",
           "actualización", "crear", "eliminar", "corregir", "archivo", "archivos", "usuario",
           "usuarios", "proyecto", "inicio", "limpieza", "mejoras", "mejora", "errores",
           "innecesarios", "guardar", "sistema", "unificando", "inicializar"},
    "pt": {"os", "do", "da", "dos", "das", "em", "na", "com", "para", "por", "que", "um", "uma",
           "não", "ao", "ajuste", "ajustes", "atualizar", "atualiza", "adicionar", "adiciona",
           "substituir", "corrigir", "criar", "arquivo", "arquivos", "tela", "faltando",
           "cadastro", "retornar", "escrever", "verificar", "garantir", "testes", "página",
           "corrige", "pacote", "painel", "jogadores"},
    "fr": {"le", "la", "les", "des", "du", "et", "pour", "avec", "dans", "sur", "une", "au",
           "aux", "est", "pas", "ajout", "ajouter", "mise", "jour", "corriger", "supprimer",
           "fichier", "fichiers", "nouveau", "nouvelle", "mineure"},
    "de": {"der", "das", "und", "mit", "für", "von", "zu", "im", "ist", "nicht", "ein", "eine",
           "auf", "dem", "bei", "hinzugefügt", "hinzufügt", "hinzufügen", "behoben", "fehler",
           "entfernen", "aktualisiert", "neue", "neuer"},
    "it": {"il", "gli", "di", "della", "con", "che", "nella", "aggiunto", "aggiunta",
           "aggiornato", "correzione"},
    "nl": {"het", "een", "van", "met", "voor", "niet", "toegevoegd", "aangepast"},
    "id": {"dan", "yang", "untuk", "dengan", "ke", "dari", "ini", "itu", "tidak", "menambahkan",
           "perbaikan", "perbaiki", "tambah", "hapus", "ubah", "keluarkan", "dokumentasi"},
}
IBERIAN = re.compile(r"(ção|ções|ão|ões|ción|ciones|cao|coes)\b|ñ", re.I)

TRAILER = re.compile(r"^(co-authored-by|signed-off-by|reviewed-by|change-id|refs?|closes?|fixes)\s*:.*$",
                     re.I | re.M)
PREFIX = re.compile(r"^\s*[\w-]+(\([^)]*\))?!?:\s*", re.M)
TECH = re.compile(
    r"https?://\S+|`[^`]*`|\$\([^)]*\)|%\w|\S+/\S+|\S+\.\w{1,5}\b|\b\w*[_\d]\w*\b|\b[a-z]+[A-Z]\w*\b|#\d+|[<>{}\[\]=]")
WORD = re.compile(r"[^\W\d_]+", re.U)


# Han ideographs, hiragana, katakana (full and half width)
CJK_NAME = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff66-\uff9f]")


def is_cjk_name(name: object) -> bool:
    """True when an author name is written in Chinese or Japanese characters.

    Only this flag is stored (author_name_cjk): author names and emails are
    not kept in the replication package.
    """
    return isinstance(name, str) and bool(CJK_NAME.search(name))


def feature_language(feature: str) -> str:
    """Language of a feature folder name such as "fix-login-redirect".

    The last path component is split on - and _; single letters are dropped,
    since they are axes or versions here ("y-axis", "v-2"), not words.
    """
    words = [w for w in re.split(r"[-_\s]+", feature.split("/")[-1]) if len(w) > 1]
    return language_of(" ".join(words))


def language_of(message: object) -> str:
    text = message if isinstance(message, str) else ""
    text = TRAILER.sub(" ", text)
    if NON_LATIN.search(text):
        return "non-latin"
    text = TECH.sub(" ", PREFIX.sub(" ", text))
    if VIETNAMESE.search(text):
        return "vi"
    if TURKISH.search(text):
        return "tr"
    if IBERIAN.search(text):
        return "es/pt"
    words = [w.lower() for w in WORD.findall(text)]
    en = sum(w in STOPWORDS["en"] for w in words)
    best, best_n = "en", en
    for lang, sw in STOPWORDS.items():
        if lang == "en":
            continue
        n = sum(w in sw and w not in STOPWORDS["en"] for w in words)
        if n >= 1 and n > best_n:
            best, best_n = lang, n
    return best
