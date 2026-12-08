"""Définition centralisée des dispositifs tactiques et positions sur le terrain (%)."""

FORMATIONS = {
    "4-3-3": {
        "label": "4-3-3 Attaque",
        "slots": [
            {"poste_code": "GB", "label": "GB", "famille": "GB", "x": 50, "y": 90},
            {"poste_code": "DG", "label": "DG", "famille": "DEF", "x": 16, "y": 72},
            {"poste_code": "DC1", "label": "DC", "famille": "DEF", "x": 38, "y": 74},
            {"poste_code": "DC2", "label": "DC", "famille": "DEF", "x": 62, "y": 74},
            {"poste_code": "DD", "label": "DD", "famille": "DEF", "x": 84, "y": 72},
            {"poste_code": "MC1", "label": "MC", "famille": "MIL", "x": 25, "y": 48},
            {"poste_code": "MDC", "label": "MDC", "famille": "MIL", "x": 50, "y": 55},
            {"poste_code": "MC2", "label": "MC", "famille": "MIL", "x": 75, "y": 48},
            {"poste_code": "AG", "label": "AG", "famille": "ATT", "x": 20, "y": 22},
            {"poste_code": "BU", "label": "BU", "famille": "ATT", "x": 50, "y": 15},
            {"poste_code": "AD", "label": "AD", "famille": "ATT", "x": 80, "y": 22},
        ],
    },
    "4-4-2": {
        "label": "4-4-2 Équilibré",
        "slots": [
            {"poste_code": "GB", "label": "GB", "famille": "GB", "x": 50, "y": 90},
            {"poste_code": "DG", "label": "DG", "famille": "DEF", "x": 16, "y": 72},
            {"poste_code": "DC1", "label": "DC", "famille": "DEF", "x": 38, "y": 74},
            {"poste_code": "DC2", "label": "DC", "famille": "DEF", "x": 62, "y": 74},
            {"poste_code": "DD", "label": "DD", "famille": "DEF", "x": 84, "y": 72},
            {"poste_code": "MG", "label": "MG", "famille": "MIL", "x": 16, "y": 46},
            {"poste_code": "MC1", "label": "MC", "famille": "MIL", "x": 38, "y": 50},
            {"poste_code": "MC2", "label": "MC", "famille": "MIL", "x": 62, "y": 50},
            {"poste_code": "MD", "label": "MD", "famille": "MIL", "x": 84, "y": 46},
            {"poste_code": "BU1", "label": "BU", "famille": "ATT", "x": 36, "y": 19},
            {"poste_code": "BU2", "label": "BU", "famille": "ATT", "x": 64, "y": 19},
        ],
    },
    "4-2-3-1": {
        "label": "4-2-3-1 Contrôle",
        "slots": [
            {"poste_code": "GB", "label": "GB", "famille": "GB", "x": 50, "y": 90},
            {"poste_code": "DG", "label": "DG", "famille": "DEF", "x": 16, "y": 74},
            {"poste_code": "DC1", "label": "DC", "famille": "DEF", "x": 38, "y": 76},
            {"poste_code": "DC2", "label": "DC", "famille": "DEF", "x": 62, "y": 76},
            {"poste_code": "DD", "label": "DD", "famille": "DEF", "x": 84, "y": 74},
            {"poste_code": "MDC1", "label": "MDC", "famille": "MIL", "x": 36, "y": 56},
            {"poste_code": "MDC2", "label": "MDC", "famille": "MIL", "x": 64, "y": 56},
            {"poste_code": "MOG", "label": "MOG", "famille": "MIL", "x": 20, "y": 35},
            {"poste_code": "MOC", "label": "MOC", "famille": "MIL", "x": 50, "y": 35},
            {"poste_code": "MOD", "label": "MOD", "famille": "MIL", "x": 80, "y": 35},
            {"poste_code": "BU", "label": "BU", "famille": "ATT", "x": 50, "y": 15},
        ],
    },
    "3-5-2": {
        "label": "3-5-2 Pistons",
        "slots": [
            {"poste_code": "GB", "label": "GB", "famille": "GB", "x": 50, "y": 90},
            {"poste_code": "DC1", "label": "DC", "famille": "DEF", "x": 26, "y": 73},
            {"poste_code": "DC2", "label": "DC", "famille": "DEF", "x": 50, "y": 75},
            {"poste_code": "DC3", "label": "DC", "famille": "DEF", "x": 74, "y": 73},
            {"poste_code": "PG", "label": "PG", "famille": "MIL", "x": 14, "y": 48},
            {"poste_code": "MC1", "label": "MC", "famille": "MIL", "x": 34, "y": 50},
            {"poste_code": "MDC", "label": "MDC", "famille": "MIL", "x": 50, "y": 56},
            {"poste_code": "MC2", "label": "MC", "famille": "MIL", "x": 66, "y": 50},
            {"poste_code": "PD", "label": "PD", "famille": "MIL", "x": 86, "y": 48},
            {"poste_code": "BU1", "label": "BU", "famille": "ATT", "x": 36, "y": 19},
            {"poste_code": "BU2", "label": "BU", "famille": "ATT", "x": 64, "y": 19},
        ],
    },
    "5-3-2": {
        "label": "5-3-2 Bloc bas",
        "slots": [
            {"poste_code": "GB", "label": "GB", "famille": "GB", "x": 50, "y": 90},
            {"poste_code": "PG", "label": "PG", "famille": "DEF", "x": 13, "y": 68},
            {"poste_code": "DC1", "label": "DC", "famille": "DEF", "x": 31, "y": 74},
            {"poste_code": "DC2", "label": "DC", "famille": "DEF", "x": 50, "y": 76},
            {"poste_code": "DC3", "label": "DC", "famille": "DEF", "x": 69, "y": 74},
            {"poste_code": "PD", "label": "PD", "famille": "DEF", "x": 87, "y": 68},
            {"poste_code": "MC1", "label": "MC", "famille": "MIL", "x": 28, "y": 48},
            {"poste_code": "MDC", "label": "MDC", "famille": "MIL", "x": 50, "y": 52},
            {"poste_code": "MC2", "label": "MC", "famille": "MIL", "x": 72, "y": 48},
            {"poste_code": "BU1", "label": "BU", "famille": "ATT", "x": 36, "y": 20},
            {"poste_code": "BU2", "label": "BU", "famille": "ATT", "x": 64, "y": 20},
        ],
    },
    "3-4-3": {
        "label": "3-4-3 Offensif",
        "slots": [
            {"poste_code": "GB", "label": "GB", "famille": "GB", "x": 50, "y": 90},
            {"poste_code": "DC1", "label": "DC", "famille": "DEF", "x": 26, "y": 74},
            {"poste_code": "DC2", "label": "DC", "famille": "DEF", "x": 50, "y": 76},
            {"poste_code": "DC3", "label": "DC", "famille": "DEF", "x": 74, "y": 74},
            {"poste_code": "MG", "label": "MG", "famille": "MIL", "x": 16, "y": 48},
            {"poste_code": "MC1", "label": "MC", "famille": "MIL", "x": 39, "y": 50},
            {"poste_code": "MC2", "label": "MC", "famille": "MIL", "x": 61, "y": 50},
            {"poste_code": "MD", "label": "MD", "famille": "MIL", "x": 84, "y": 48},
            {"poste_code": "AG", "label": "AG", "famille": "ATT", "x": 20, "y": 21},
            {"poste_code": "BU", "label": "BU", "famille": "ATT", "x": 50, "y": 16},
            {"poste_code": "AD", "label": "AD", "famille": "ATT", "x": 80, "y": 21},
        ],
    },
}


def get_formation_slots(dispositif: str):
    """Retourne la liste des 11 postes d'un dispositif (4-3-3 par défaut)."""
    return FORMATIONS.get(dispositif, FORMATIONS["4-3-3"])["slots"]
