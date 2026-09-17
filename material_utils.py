import re
from typing import Tuple

def normalize_text(text: str) -> str:
    """Standardize unicode characters, quotes, multiplication signs, and whitespace."""
    if not text:
        return ""
    s = str(text).strip()
    # Normalize unicode double & single quotes and primes
    s = s.replace('“', '"').replace('”', '"').replace('″', '"').replace('″', '"').replace('„', '"')
    s = s.replace('‘', "'").replace('’', "'").replace('′', "'")
    # Normalize multiplication signs
    s = s.replace('×', 'x').replace('✕', 'x').replace('✖', 'x')
    # Collapse multiple whitespaces to single space
    s = re.sub(r'\s+', ' ', s)
    return s.strip()


def normalize_name(name: str) -> str:
    """Normalize material name: trimmed, lowercased, single-spaced."""
    if not name:
        return ""
    s = normalize_text(name).lower()
    return s


def normalize_spec(spec: str) -> str:
    """
    Normalize specification string.
    Handles dimension formatting such as:
    18" x 36", 18"×36", 18 x 36, 18  x  36 -> 18 x 36
    Bracket 12" -> 12"
    Preserves dimensional differences (18 x 36 != 15 x 36, 12 != 15).
    """
    if not spec:
        return ""
    s = normalize_text(spec).lower()

    # Standardize spaces around dimension multiplication operators: e.g. 18"x 36" -> 18" x 36"
    s = re.sub(r'\s*([x*])\s*', ' x ', s)

    # Standardize dimensions like 18" x 36" vs 18 x 36 to consistent format:
    # If pattern has digits followed by optional quotes separated by 'x'
    s = re.sub(r'(\d+(?:\.\d+)?)\s*["\']?\s*x\s*(\d+(?:\.\d+)?)\s*["\']?', r'\1 x \2', s)

    # Standardize single dimension with quotes, e.g. 15 " -> 15"
    s = re.sub(r'(\d+(?:\.\d+)?)\s*["\']', r'\1"', s)

    # Collapse internal whitespace
    s = re.sub(r'\s+', ' ', s).strip()
    return s


def normalize_unit(unit: str) -> str:
    """Standardize material unit string."""
    if not unit:
        return "pcs"
    u = normalize_text(unit).lower()
    u_clean = re.sub(r'\.', '', u).strip()
    u_clean = re.sub(r'\s+', ' ', u_clean)
    mapping = {
        'pcs': 'pcs',
        'pc': 'pcs',
        'piece': 'pcs',
        'pieces': 'pcs',
        'nos': 'pcs',
        'no': 'pcs',
        'meter': 'meter',
        'meters': 'meter',
        'm': 'meter',
        'mtr': 'meter',
        'kg': 'kg',
        'kgs': 'kg',
        'kilogram': 'kg',
        'sheet': 'sheet',
        'sheets': 'sheet',
        'set': 'set',
        'sets': 'set',
        'liter': 'liter',
        'liters': 'liter',
        'ltr': 'liter',
        'box': 'box',
        'boxes': 'box',
        'ft': 'ft',
        'feet': 'ft',
        'sq ft': 'sq ft',
        'sqft': 'sq ft',
        'sq m': 'sq m',
        'sqm': 'sq m'
    }
    return mapping.get(u_clean, mapping.get(u, u_clean))


def get_material_identity_key(name: str, spec: str = "", unit: str = "pcs") -> str:
    """
    Calculate canonical material identity key:
    normalized_name :: normalized_spec :: normalized_unit
    """
    n = normalize_name(name)
    s = normalize_spec(spec)
    u = normalize_unit(unit)
    return f"{n}::{s}::{u}"


def parse_material_desc(desc: str) -> Tuple[str, str]:
    """
    Extract name and specification from a free-text material description.
    e.g.:
      '18" x 36" Shelf' -> ('Shelf', '18" x 36"')
      '12" Bracket' -> ('Bracket', '12"')
      '5 x 3 T Type lag' -> ('T Type lag', '5 x 3')
      'Shelf' -> ('Shelf', '')
    """
    if not desc:
        return "", ""
    raw = normalize_text(desc)
    
    # Check if starts with dimension like 18" x 36" or 18 x 36 or 5'
    dim_match = re.match(r'^([\d\.\'"]+\s*(?:x\s*[\d\.\'"]+)?)\s+(.+)$', raw, re.IGNORECASE)
    if dim_match:
        spec_part = dim_match.group(1).strip()
        name_part = dim_match.group(2).strip()
        return name_part, spec_part

    # Check if ends with dimension: e.g. "Shelf 18x36"
    dim_end_match = re.match(r'^(.+?)\s+([\d\.\'"]+\s*(?:x\s*[\d\.\'"]+)?)$', raw, re.IGNORECASE)
    if dim_end_match:
        name_part = dim_end_match.group(1).strip()
        spec_part = dim_end_match.group(2).strip()
        return name_part, spec_part

    return raw, ""
