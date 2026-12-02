"""
AI Logo Resolver Engine for AI Video Editor
Intelligently matches and resolves AI brand logos based on model names, aliases,
script transcripts, and background video footage luminance.
"""

import os
import json
import re
from typing import Dict, List, Optional, Any

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
# Check whether manifest is in current dir or in 'logos' subdirectory
if os.path.exists(os.path.join(CURRENT_DIR, "manifest.json")):
    MANIFEST_PATH = os.path.join(CURRENT_DIR, "manifest.json")
    ASSETS_DIR = CURRENT_DIR
elif os.path.exists(os.path.join(CURRENT_DIR, "logos", "manifest.json")):
    MANIFEST_PATH = os.path.join(CURRENT_DIR, "logos", "manifest.json")
    ASSETS_DIR = os.path.join(CURRENT_DIR, "logos")
else:
    MANIFEST_PATH = os.path.join(r"d:\All Data\All Vs code projects\AI Video Editor\logos", "manifest.json")
    ASSETS_DIR = r"d:\All Data\All Vs code projects\AI Video Editor\logos"

_MANIFEST_CACHE = None

def load_manifest() -> Dict[str, Any]:
    global _MANIFEST_CACHE
    if _MANIFEST_CACHE is None:
        with open(MANIFEST_PATH, "r", encoding="utf-8") as f:
            _MANIFEST_CACHE = json.load(f)
    return _MANIFEST_CACHE

def resolve_logo(
    query: str,
    variant: str = "adaptive",
    bg_luminance: Optional[float] = None,
    preferred_format: str = "png"
) -> Optional[Dict[str, Any]]:
    """
    Resolve an AI logo given a model name, alias, or search term.
    
    Args:
        query: Name or alias (e.g. 'claude', 'gpt-4o', 'sonnet', 'sora', 'midjourney v6')
        variant: 'adaptive' | 'bright' | 'dark' | 'color' | 'wordmark'
                 - 'bright': Pure white logo (recommended for dark video footage)
                 - 'dark': Pure black/dark logo (recommended for bright daylight footage)
                 - 'color': Official brand colored logo
                 - 'wordmark': Full logo with typography
                 - 'adaptive': Intelligently picks based on bg_luminance
        bg_luminance: Float 0.0 (pitch black) to 1.0 (pure white).
                      If provided and variant=='adaptive':
                        luminance < 0.45 -> picks 'bright' (white)
                        luminance > 0.60 -> picks 'dark' (black)
                        else -> picks 'color'
        preferred_format: 'png' or 'svg'
        
    Returns:
        Dictionary with model metadata and absolute/relative file paths, or None if not found.
    """
    manifest = load_manifest()
    models = manifest.get("models", {})
    query_clean = query.strip().lower()

    # Exact ID match first
    matched_id = None
    if query_clean in models:
        matched_id = query_clean
    else:
        # Search aliases and names
        best_score = 0
        for m_id, data in models.items():
            names_to_check = [m_id, data.get("name", "").lower()] + [a.lower() for a in data.get("aliases", [])]
            for candidate in names_to_check:
                if query_clean == candidate:
                    matched_id = m_id
                    best_score = 100
                    break
                elif re.search(r'\b' + re.escape(candidate) + r'\b', query_clean):
                    score = len(candidate)
                    if score > best_score:
                        best_score = score
                        matched_id = m_id
            if best_score == 100:
                break

    if not matched_id:
        return None

    model = models[matched_id]
    paths = model.get("paths", {})

    # Determine chosen variant
    chosen_variant = variant
    if variant == "adaptive":
        if bg_luminance is not None:
            if bg_luminance < 0.45:
                chosen_variant = "bright"
            elif bg_luminance > 0.60:
                chosen_variant = "dark"
            else:
                chosen_variant = "color" if paths.get("color") else "bright"
        else:
            chosen_variant = "color" if paths.get("color") else "bright"

    # Select relative path
    rel_path = None
    if preferred_format == "svg":
        if chosen_variant == "color" and paths.get("svg_color"):
            rel_path = paths.get("svg_color")
        elif chosen_variant == "wordmark" and paths.get("svg_wordmark"):
            rel_path = paths.get("svg_wordmark")
        else:
            rel_path = paths.get("svg_mono") or paths.get("svg_color")

    if not rel_path:
        if chosen_variant == "bright":
            rel_path = paths.get("bright") or paths.get("color")
        elif chosen_variant == "dark":
            rel_path = paths.get("dark") or paths.get("color")
        elif chosen_variant == "color":
            rel_path = paths.get("color") or paths.get("bright")
        elif chosen_variant == "wordmark":
            if bg_luminance is not None and bg_luminance > 0.5:
                rel_path = paths.get("wordmark_dark") or paths.get("wordmark_bright")
            else:
                rel_path = paths.get("wordmark_bright") or paths.get("wordmark_dark")

    # Fallbacks if target variant is missing
    if not rel_path:
        rel_path = paths.get("bright") or paths.get("color") or paths.get("dark")

    abs_path = os.path.normpath(os.path.join(ASSETS_DIR, rel_path)) if rel_path else None

    return {
        "id": model["id"],
        "name": model["name"],
        "category": model["category"],
        "brandColor": model["brandColor"],
        "description": model["description"],
        "resolvedVariant": chosen_variant,
        "relativePath": rel_path,
        "absolutePath": abs_path,
        "availablePaths": paths
    }

def detect_logos_in_transcript(
    transcript_text: str,
    variant: str = "adaptive",
    bg_luminance: Optional[float] = None
) -> List[Dict[str, Any]]:
    """
    Scan a video script or audio transcript for AI mentions and return all resolved logos.
    """
    manifest = load_manifest()
    models = manifest.get("models", {})
    text_lower = transcript_text.lower()
    
    found_models = {}
    
    for m_id, data in models.items():
        candidates = [m_id, data.get("name", "").lower()] + [a.lower() for a in data.get("aliases", [])]
        # Sort candidate aliases longest first to prevent short aliases shadowing longer ones
        candidates.sort(key=len, reverse=True)
        
        for cand in candidates:
            # Match whole words only
            pattern = r'\b' + re.escape(cand) + r'\b'
            matches = list(re.finditer(pattern, text_lower))
            if matches:
                first_pos = matches[0].start()
                if m_id not in found_models or first_pos < found_models[m_id]["first_position"]:
                    resolved = resolve_logo(m_id, variant=variant, bg_luminance=bg_luminance)
                    if resolved:
                        found_models[m_id] = {
                            "model": resolved,
                            "first_position": first_pos,
                            "matched_term": cand,
                            "mention_count": len(matches)
                        }
                break

    # Return sorted by order of appearance in script
    sorted_matches = sorted(found_models.values(), key=lambda x: x["first_position"])
    return [item["model"] for item in sorted_matches]

def get_brand_color(query: str) -> str:
    """Return the official hex brand color for an AI tool."""
    res = resolve_logo(query)
    return res["brandColor"] if res else "#64748B"

if __name__ == "__main__":
    import sys
    test_query = sys.argv[1] if len(sys.argv) > 1 else "In this video we compare OpenAI o3 with Anthropic Claude 3.7 Sonnet and Suno music"
    print(f"=== TESTING AI SCRIPT DETECTION FOR: '{test_query}' ===")
    detected = detect_logos_in_transcript(test_query, bg_luminance=0.15)
    for logo in detected:
        print(f"[{logo['category']}] {logo['name']} ({logo['brandColor']})")
        print(f"   Variant: {logo['resolvedVariant']} -> {logo['relativePath']}")
        print(f"   Absolute Path: {logo['absolutePath']}")
