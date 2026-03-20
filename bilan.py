"""
bilan.py — Système de bilan, analyse et conseils pour Baccarat AI
"""

import json
import os
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple
from config import ALL_SUITS, SUIT_DISPLAY, SUIT_DISPLAY_FULL, SUIT_NAME_FR

DAILY_HISTORY_FILE = 'daily_stats.json'
END_OF_DAY_GAME = 1440


# ============================================================================
# STRUCTURES DE DONNÉES DU BILAN
# ============================================================================

bilan_game_history: List[Dict] = []          # Historique complet des jeux
bilan_gap_events: Dict[str, List[Dict]] = {  # Événements de manque par costume
    suit: [] for suit in ALL_SUITS
}
bilan_suit_appearances: Dict[str, int] = {   # Total apparitions par costume
    suit: 0 for suit in ALL_SUITS
}
bilan_current_gap: Dict[str, int] = {        # Écart courant par costume
    suit: 0 for suit in ALL_SUITS
}
bilan_max_gap: Dict[str, int] = {            # Écart max historique
    suit: 0 for suit in ALL_SUITS
}
bilan_gap_start_game: Dict[str, int] = {     # Jeu où le manque courant a commencé
    suit: 0 for suit in ALL_SUITS
}
bilan_total_games: int = 0
bilan_first_game: int = 0
bilan_last_game: int = 0

# Prédictions: résultats
bilan_predictions: List[Dict] = []           # {game, suit, rattrapage, status, timestamp}

# Snapshots horaires pour évolution
bilan_hourly_snapshots: List[Dict] = []      # {hour_label, timestamp, appearances, gap_max, total_games}

# Écarts enregistrés (gaps terminés): pour analyse historique
bilan_recorded_gaps: Dict[str, List[Dict]] = {
    suit: [] for suit in ALL_SUITS
}

MAX_GAME_HISTORY = 2000


# ============================================================================
# MISE À JOUR DU BILAN (appelée pour chaque nouveau jeu)
# ============================================================================

def update_bilan(game_number: int, player_suits: List[str], timestamp: Optional[datetime] = None):
    global bilan_total_games, bilan_first_game, bilan_last_game

    if timestamp is None:
        timestamp = datetime.now()

    # Vérifier si ce jeu a déjà été traité
    if bilan_last_game >= game_number and bilan_first_game > 0:
        return

    if bilan_first_game == 0:
        bilan_first_game = game_number
    bilan_last_game = game_number
    bilan_total_games += 1

    # Enregistrer dans l'historique
    bilan_game_history.append({
        'game': game_number,
        'suits': list(player_suits),
        'timestamp': timestamp
    })
    if len(bilan_game_history) > MAX_GAME_HISTORY:
        bilan_game_history.pop(0)

    # Mettre à jour les apparitions et les écarts
    for suit in ALL_SUITS:
        if suit in player_suits:
            bilan_suit_appearances[suit] += 1

            # Si on avait un écart en cours → l'enregistrer
            if bilan_current_gap[suit] > 0:
                gap_val = bilan_current_gap[suit]
                start_g = bilan_gap_start_game[suit]
                bilan_recorded_gaps[suit].append({
                    'gap': gap_val,
                    'start_game': start_g,
                    'end_game': game_number - 1,
                    'timestamp': timestamp
                })
                if len(bilan_recorded_gaps[suit]) > 500:
                    bilan_recorded_gaps[suit].pop(0)

                bilan_current_gap[suit] = 0
                bilan_gap_start_game[suit] = 0
        else:
            # Costume absent
            if bilan_current_gap[suit] == 0:
                bilan_gap_start_game[suit] = game_number

            bilan_current_gap[suit] += 1

            if bilan_current_gap[suit] > bilan_max_gap[suit]:
                bilan_max_gap[suit] = bilan_current_gap[suit]

    # Snapshot horaire (toutes les heures)
    _maybe_save_hourly_snapshot(game_number, timestamp)


def add_bilan_prediction(game_number: int, suit: str, rattrapage: int, status: str):
    """Enregistre le résultat d'une prédiction dans le bilan."""
    bilan_predictions.append({
        'game': game_number,
        'suit': suit,
        'rattrapage': rattrapage,
        'status': status,  # 'gagne' ou 'perdu'
        'timestamp': datetime.now()
    })
    if len(bilan_predictions) > 1000:
        bilan_predictions.pop(0)


def _maybe_save_hourly_snapshot(game_number: int, timestamp: datetime):
    """Sauvegarde un snapshot si l'heure a changé."""
    if not bilan_hourly_snapshots:
        _save_snapshot(game_number, timestamp)
        return

    last = bilan_hourly_snapshots[-1]
    last_ts = last['timestamp']
    if timestamp.hour != last_ts.hour or (timestamp - last_ts).total_seconds() > 3600:
        _save_snapshot(game_number, timestamp)


def _save_snapshot(game_number: int, timestamp: datetime):
    """Sauvegarde un snapshot horaire de l'état actuel."""
    bilan_hourly_snapshots.append({
        'hour_label': timestamp.strftime('%Hh%M'),
        'timestamp': timestamp,
        'game': game_number,
        'appearances': dict(bilan_suit_appearances),
        'gap_max': dict(bilan_max_gap),
        'current_gap': dict(bilan_current_gap),
        'total_games': bilan_total_games,
    })
    if len(bilan_hourly_snapshots) > 48:
        bilan_hourly_snapshots.pop(0)


# ============================================================================
# CALCUL DES STATISTIQUES
# ============================================================================

def get_recent_appearances(n_games: int = 50) -> Dict[str, int]:
    """Calcule les apparitions sur les N derniers jeux."""
    recent = bilan_game_history[-n_games:] if len(bilan_game_history) >= n_games else bilan_game_history
    counts = {suit: 0 for suit in ALL_SUITS}
    for entry in recent:
        for suit in entry['suits']:
            if suit in counts:
                counts[suit] += 1
    return counts


def get_prediction_stats() -> Dict:
    """Calcule les stats des prédictions (win rate, rattrapage moyen, etc.)."""
    total = len(bilan_predictions)
    if total == 0:
        return {'total': 0, 'wins': 0, 'losses': 0, 'win_rate': 0, 'rattrapage': {0: 0, 1: 0, 2: 0, 3: 0}}

    wins = sum(1 for p in bilan_predictions if p['status'] == 'gagne')
    losses = total - wins
    win_rate = (wins / total * 100) if total > 0 else 0

    rattrapage_dist = {0: 0, 1: 0, 2: 0, 3: 0}
    for p in bilan_predictions:
        if p['status'] == 'gagne':
            r = p.get('rattrapage', 0)
            rattrapage_dist[r] = rattrapage_dist.get(r, 0) + 1

    # Stats par costume
    by_suit = {}
    for suit in ALL_SUITS:
        suit_preds = [p for p in bilan_predictions if p['suit'] == suit]
        s_total = len(suit_preds)
        s_wins = sum(1 for p in suit_preds if p['status'] == 'gagne')
        by_suit[suit] = {
            'total': s_total,
            'wins': s_wins,
            'losses': s_total - s_wins,
            'win_rate': (s_wins / s_total * 100) if s_total > 0 else 0
        }

    return {
        'total': total,
        'wins': wins,
        'losses': losses,
        'win_rate': win_rate,
        'rattrapage': rattrapage_dist,
        'by_suit': by_suit
    }


def get_gap_stats() -> Dict[str, Dict]:
    """Analyse les écarts (manques) par costume."""
    stats = {}
    for suit in ALL_SUITS:
        recorded = bilan_recorded_gaps[suit]
        current = bilan_current_gap[suit]
        max_g = bilan_max_gap[suit]

        if recorded:
            avg_gap = sum(r['gap'] for r in recorded) / len(recorded)
            # Écart max sur les 20 derniers
            recent_gaps = [r['gap'] for r in recorded[-20:]]
            recent_max = max(recent_gaps) if recent_gaps else 0
        else:
            avg_gap = 0
            recent_max = 0

        stats[suit] = {
            'current': current,
            'max_ever': max_g,
            'avg': round(avg_gap, 1),
            'recent_max': recent_max,
            'count': len(recorded),
            'start_game': bilan_gap_start_game.get(suit, 0)
        }
    return stats


def get_hourly_evolution() -> Optional[Dict]:
    """Calcule l'évolution entre les 2 derniers snapshots."""
    if len(bilan_hourly_snapshots) < 2:
        return None

    prev = bilan_hourly_snapshots[-2]
    curr = bilan_hourly_snapshots[-1]

    evolution = {
        'from_label': prev['hour_label'],
        'to_label': curr['hour_label'],
        'from_game': prev['game'],
        'to_game': curr['game'],
        'suit_changes': {}
    }

    # Variations d'apparition (différence brute sur la fenêtre)
    for suit in ALL_SUITS:
        prev_count = prev['appearances'].get(suit, 0)
        curr_count = curr['appearances'].get(suit, 0)
        prev_total = prev['total_games']
        curr_total = curr['total_games']

        prev_pct = (prev_count / prev_total * 100) if prev_total > 0 else 0
        curr_pct = (curr_count / curr_total * 100) if curr_total > 0 else 0
        delta = curr_pct - prev_pct

        prev_max = prev['gap_max'].get(suit, 0)
        curr_max = curr['gap_max'].get(suit, 0)
        gap_delta = curr_max - prev_max

        evolution['suit_changes'][suit] = {
            'prev_pct': round(prev_pct, 1),
            'curr_pct': round(curr_pct, 1),
            'delta': round(delta, 1),
            'prev_gap_max': prev_max,
            'curr_gap_max': curr_max,
            'gap_delta': gap_delta
        }

    return evolution


# ============================================================================
# GÉNÉRATION DES CONSEILS
# ============================================================================

def generate_conseils(current_b: int, current_bz: int) -> str:
    """Génère des conseils intelligents basés sur l'analyse complète."""
    lines = []

    total_games = bilan_total_games
    if total_games < 20:
        return "⏳ Pas assez de données pour générer des conseils (minimum 20 jeux)."

    pred_stats = get_prediction_stats()
    gap_stats = get_gap_stats()
    win_rate = pred_stats['win_rate']
    total_preds = pred_stats['total']

    # ── Analyse des écarts ────────────────────────────────────────────────────
    all_max_gaps = {suit: gap_stats[suit]['max_ever'] for suit in ALL_SUITS}
    all_avg_gaps = {suit: gap_stats[suit]['avg'] for suit in ALL_SUITS}
    overall_avg = sum(all_avg_gaps.values()) / 4 if any(v > 0 for v in all_avg_gaps.values()) else 0

    # ── Recommandation B ──────────────────────────────────────────────────────
    if overall_avg > 0:
        suggested_b = max(2, min(8, round(overall_avg * 0.8)))
    else:
        suggested_b = current_b

    lines.append("🔬 **ANALYSE COMPLÈTE DES DONNÉES**")
    lines.append(f"📊 Basée sur **{total_games}** jeux | Jeu #{bilan_first_game} → #{bilan_last_game}")
    if total_preds > 0:
        lines.append(f"🎯 {total_preds} prédictions | Taux de réussite: **{win_rate:.1f}%**")
    lines.append("")

    # ── Analyse par costume ───────────────────────────────────────────────────
    lines.append("━━━━━━━━━━━━━━━━━━━━━━━━━━")
    lines.append("📉 **ANALYSE DES MANQUEMENTS PAR COSTUME**")
    lines.append("━━━━━━━━━━━━━━━━━━━━━━━━━━")

    for suit in ALL_SUITS:
        s = gap_stats[suit]
        name = SUIT_NAME_FR.get(suit, suit)
        disp = SUIT_DISPLAY.get(suit, suit)
        curr = s['current']
        max_e = s['max_ever']
        avg = s['avg']
        cnt = s['count']

        risk = ""
        if curr > 0:
            fill = min(10, round(curr / max(max_e, 1) * 10)) if max_e > 0 else 0
            bar = "🟥" * fill + "⬜" * (10 - fill)
            risk_pct = (curr / max_e * 100) if max_e > 0 else 0
            if risk_pct >= 80:
                risk = "🚨 CRITIQUE"
            elif risk_pct >= 50:
                risk = "⚠️ À surveiller"
            else:
                risk = "🟢 OK"
            gap_info = f"Manque actuel: **{curr}** jeux ({risk})"
        else:
            gap_info = "✅ Présent"

        lines.append(
            f"{disp} **{name}** — {gap_info}\n"
            f"   Écart max: {max_e} | Moy: {avg} | Occurrences: {cnt}"
        )

    lines.append("")

    # ── Conseils B et Bz ─────────────────────────────────────────────────────
    lines.append("━━━━━━━━━━━━━━━━━━━━━━━━━━")
    lines.append("💡 **RECOMMANDATIONS DE PARAMÈTRES**")
    lines.append("━━━━━━━━━━━━━━━━━━━━━━━━━━")
    lines.append(f"📌 Configuration actuelle: **B={current_b}** | **Bz={current_bz}**")
    lines.append("")

    if total_preds >= 5:
        r0 = pred_stats['rattrapage'].get(0, 0)
        r1 = pred_stats['rattrapage'].get(1, 0)
        r2 = pred_stats['rattrapage'].get(2, 0)
        r3 = pred_stats['rattrapage'].get(3, 0)

        r0_pct = (r0 / max(total_preds, 1)) * 100
        r12_pct = ((r1 + r2) / max(total_preds, 1)) * 100

        if win_rate >= 70 and r0_pct >= 50:
            lines.append(f"✅ **B={current_b}** semble optimal — {win_rate:.0f}% de réussite dont {r0_pct:.0f}% directs.")
            lines.append("   → Maintenez votre configuration actuelle.")
        elif win_rate < 50:
            if overall_avg > current_b:
                lines.append(f"⚠️ Taux faible ({win_rate:.0f}%). L'écart moyen ({overall_avg:.1f}) dépasse B={current_b}.")
                lines.append(f"   → 💡 Sossou Kouamé, essayez **B={suggested_b}** pour déclencher plus tard.")
            else:
                lines.append(f"⚠️ Taux faible ({win_rate:.0f}%). Essayez de diminuer B.")
                lines.append(f"   → 💡 Recommandation: **B={max(2, current_b - 1)}**")
        elif r12_pct > 40:
            lines.append(f"📊 Beaucoup de rattrapages R1/R2 ({r12_pct:.0f}%). Le signal arrive un peu tard.")
            lines.append(f"   → 💡 Essayez **B={max(2, current_b - 1)}** pour anticiper plus tôt.")
        else:
            lines.append(f"📊 Performance correcte ({win_rate:.0f}%). B={current_b} est raisonnable.")

        lines.append("")

        # Conseil Bz
        if overall_avg > 0:
            if current_bz > overall_avg:
                lines.append(f"📈 **Bz={current_bz}** est élevé vs l'écart moyen ({overall_avg:.1f}).")
                lines.append(f"   → 💡 Essayez **Bz={max(1, current_bz - 1)}** pour plus de sensibilité.")
            elif current_bz < overall_avg * 0.5:
                lines.append(f"📈 **Bz={current_bz}** est très bas — risque de faux signaux.")
                lines.append(f"   → 💡 Essayez **Bz={min(5, current_bz + 1)}** pour plus de stabilité.")
            else:
                lines.append(f"📈 **Bz={current_bz}** semble bien calibré par rapport à l'écart moyen ({overall_avg:.1f}).")

    else:
        lines.append(f"⏳ Pas encore assez de prédictions pour des conseils B/Bz.")
        lines.append(f"   → Au moins 5 prédictions nécessaires (actuellement: {total_preds})")

    # ── Comparaison avec J-1 ──────────────────────────────────────────────────
    yesterday = load_yesterday_summary()
    if yesterday:
        lines.append("")
        lines.append("━━━━━━━━━━━━━━━━━━━━━━━━━━")
        lines.append(f"📅 **COMPARAISON AVEC J-1 ({yesterday.get('date','?')})**")
        lines.append("━━━━━━━━━━━━━━━━━━━━━━━━━━")

        wr_yest = yesterday.get('win_rate', 0)
        wr_today = win_rate
        wr_delta = wr_today - wr_yest
        wr_arrow = "↗️ En progression" if wr_delta > 2 else ("↘️ En baisse" if wr_delta < -2 else "➡️ Stable")
        lines.append(f"🏆 Taux de réussite : Hier **{wr_yest:.1f}%** → Aujourd'hui **{wr_today:.1f}%** {wr_arrow} ({wr_delta:+.1f}%)")

        b_yest = yesterday.get('b_used', current_b)
        bz_yest = yesterday.get('bz_used', current_bz)
        if b_yest != current_b:
            lines.append(f"⚙️ B utilisé hier : {b_yest} → aujourd'hui : {current_b}")
        if bz_yest != current_bz:
            lines.append(f"⚙️ Bz utilisé hier : {bz_yest} → aujourd'hui : {current_bz}")

        lines.append("")
        lines.append("🃏 **Variation des fréquences (hier → aujourd'hui) :**")
        yest_appear = yesterday.get('suit_appearances', {})
        yest_total = yesterday.get('total_games', 1)
        for suit in ALL_SUITS:
            name = SUIT_NAME_FR.get(suit, suit)
            disp = SUIT_DISPLAY.get(suit, suit)
            pct_t = (bilan_suit_appearances[suit] / total_games * 100) if total_games > 0 else 0
            pct_y = (yest_appear.get(suit, 0) / yest_total * 100) if yest_total > 0 else 0
            delta = pct_t - pct_y
            arrow = "↗️" if delta > 2 else ("↘️" if delta < -2 else "➡️")
            note = " — surveiller !" if delta < -5 else (" — en hausse !" if delta > 5 else "")
            lines.append(f"  {disp} {name} : {pct_y:.1f}% → {pct_t:.1f}% {arrow}{note}")

        lines.append("")
        lines.append("📊 **Écarts max (hier → aujourd'hui) :**")
        yest_gaps = yesterday.get('gap_max', {})
        for suit in ALL_SUITS:
            name = SUIT_NAME_FR.get(suit, suit)
            disp = SUIT_DISPLAY.get(suit, suit)
            g_t = all_max_gaps[suit]
            g_y = yest_gaps.get(suit, 0)
            d = g_t - g_y
            if d > 0:
                lines.append(f"  {disp} {name} : {g_y} → {g_t} (+{d}) ⚠️ écart qui s'allonge")
            elif d < 0:
                lines.append(f"  {disp} {name} : {g_y} → {g_t} ({d}) ✅ amélioration")
            else:
                lines.append(f"  {disp} {name} : {g_t} ➡️ stable")

        if wr_delta < -5 and total_preds >= 5:
            lines.append("")
            lines.append("⚠️ **Baisse notable par rapport à hier.** Vérifiez vos paramètres B et Bz.")
        elif wr_delta > 5 and total_preds >= 5:
            lines.append("")
            lines.append("🎉 **Nette amélioration par rapport à hier !** Votre configuration est efficace.")

    return "\n".join(lines)


# ============================================================================
# FORMATAGE DU BILAN COMPLET
# ============================================================================

def format_bilan_complet(current_b: int, current_bz: int) -> List[str]:
    """Retourne le bilan complet sous forme de liste de messages (pour éviter la limite Telegram)."""
    messages = []
    now = datetime.now()
    total = bilan_total_games

    if total == 0:
        return ["⏳ Aucune donnée disponible. Attendez que le bot traite quelques jeux."]

    pred_stats = get_prediction_stats()
    gap_stats = get_gap_stats()
    recent_50 = get_recent_appearances(50)
    recent_20 = get_recent_appearances(20)
    evolution = get_hourly_evolution()

    # ── MESSAGE 1 : En-tête + prédictions ───────────────────────────────────
    m1 = []
    m1.append("📊 **BILAN COMPLET — BACCARAT AI**")
    m1.append(f"🕐 {now.strftime('%d/%m/%Y %H:%M:%S')}")
    m1.append(f"🎮 Jeux analysés: **{total}** (#{bilan_first_game} → #{bilan_last_game})")
    m1.append("")

    total_preds = pred_stats['total']
    if total_preds > 0:
        m1.append("━━━━━━━━━━━━━━━━━━━━━━━━━━")
        m1.append("🎯 **BILAN DES PRÉDICTIONS**")
        m1.append("━━━━━━━━━━━━━━━━━━━━━━━━━━")
        m1.append(f"📈 Total: **{total_preds}** | ✅ Gagnées: **{pred_stats['wins']}** | ❌ Perdues: **{pred_stats['losses']}**")
        m1.append(f"🏆 Taux de réussite: **{pred_stats['win_rate']:.1f}%**")
        m1.append("")

        r = pred_stats['rattrapage']
        r_total = sum(r.values())
        if r_total > 0:
            m1.append("📊 Distribution des gains:")
            for level, label in [(0, "Direct R0"), (1, "Rattrapage R1"), (2, "Rattrapage R2"), (3, "Rattrapage R3")]:
                count = r.get(level, 0)
                pct = (count / r_total * 100) if r_total > 0 else 0
                bar = "🟩" * round(pct / 10) + "⬜" * (10 - round(pct / 10))
                m1.append(f"  {bar} {label}: {count} ({pct:.0f}%)")
        m1.append("")

        # Par costume
        m1.append("🎯 Par costume:")
        for suit in ALL_SUITS:
            bs = pred_stats['by_suit'].get(suit, {})
            if bs.get('total', 0) > 0:
                name = SUIT_NAME_FR.get(suit, suit)
                disp = SUIT_DISPLAY.get(suit, suit)
                wr = bs['win_rate']
                m1.append(f"  {disp} {name}: {bs['wins']}/{bs['total']} ({wr:.0f}%)")
    else:
        m1.append("🎯 **Prédictions:** Aucune encore enregistrée.")

    messages.append("\n".join(m1))

    # ── MESSAGE 2 : Manquements en cours + écarts ────────────────────────────
    m2 = []
    m2.append("━━━━━━━━━━━━━━━━━━━━━━━━━━")
    m2.append("⏳ **MANQUES EN COURS**")
    m2.append("━━━━━━━━━━━━━━━━━━━━━━━━━━")

    presentes = []
    for suit in ALL_SUITS:
        s = gap_stats[suit]
        name = SUIT_NAME_FR.get(suit, suit)
        disp = SUIT_DISPLAY.get(suit, suit)
        curr = s['current']
        max_e = s['max_ever']
        avg = s['avg']
        start_g = s['start_game']

        if curr == 0:
            presentes.append(f"{disp} {name}")
            continue

        risk_pct = (curr / max_e * 100) if max_e > 0 else 0
        if risk_pct >= 80:
            icon = "🚨"
            note = f"CRITIQUE — proche du max ({max_e})"
        elif risk_pct >= 50:
            icon = "⚠️"
            note = f"À surveiller — {risk_pct:.0f}% du max"
        elif curr >= current_b:
            icon = "🟡"
            note = f"seuil B atteint ({current_b})"
        else:
            icon = "🟢"
            note = f"{curr}/{current_b} — en cours"

        start_info = f"depuis #{start_g}" if start_g > 0 else ""
        m2.append(f"{icon} {disp} **{name}** : **{curr}** jeux {start_info}")
        m2.append(f"   Max jamais: {max_e} | Moy: {avg} | {note}")

    if presentes:
        m2.append(f"✅ Présents régulièrement: {', '.join(presentes)}")

    m2.append("")
    m2.append("━━━━━━━━━━━━━━━━━━━━━━━━━━")
    m2.append("📊 **ÉCARTS HISTORIQUES PAR COSTUME**")
    m2.append("━━━━━━━━━━━━━━━━━━━━━━━━━━")

    sorted_suits = sorted(ALL_SUITS, key=lambda s: gap_stats[s]['max_ever'], reverse=True)
    for suit in sorted_suits:
        s = gap_stats[suit]
        name = SUIT_NAME_FR.get(suit, suit)
        disp = SUIT_DISPLAY.get(suit, suit)
        max_e = s['max_ever']
        avg = s['avg']
        cnt = s['count']
        recent_m = s['recent_max']

        if cnt == 0:
            m2.append(f"{disp} **{name}** — Aucun écart enregistré")
            continue

        # Trouver le jeu de l'écart max
        recorded = bilan_recorded_gaps[suit]
        max_event = max(recorded, key=lambda x: x['gap']) if recorded else None
        max_info = f"[#{max_event['start_game']}→#{max_event['end_game']}]" if max_event else ""

        m2.append(
            f"{disp} **{name}** :\n"
            f"   Max: **{max_e}** jeux {max_info} | Moy: {avg} | Récent max: {recent_m} | {cnt} épisodes"
        )

    messages.append("\n".join(m2))

    # ── MESSAGE 3 : Fréquences des costumes ──────────────────────────────────
    m3 = []
    m3.append("━━━━━━━━━━━━━━━━━━━━━━━━━━")
    m3.append(f"🃏 **FRÉQUENCE DES COSTUMES (JOUEUR)**")
    m3.append("━━━━━━━━━━━━━━━━━━━━━━━━━━")
    m3.append(f"Jeu #{bilan_first_game} → #{bilan_last_game} — {total} jeux analysés :")
    m3.append("")
    m3.append("📋 Nombre d'apparitions :")

    sorted_by_appear = sorted(ALL_SUITS, key=lambda s: bilan_suit_appearances[s], reverse=True)

    for suit in sorted_by_appear:
        count = bilan_suit_appearances[suit]
        pct = (count / total * 100) if total > 0 else 0
        name = SUIT_NAME_FR.get(suit, suit)
        disp = SUIT_DISPLAY.get(suit, suit)
        filled = round(pct / 5)
        bar = "🟦" * filled + "⬜" * (20 - filled)
        if suit == sorted_by_appear[0]:
            rank = "🔺"
        elif suit == sorted_by_appear[-1]:
            rank = "🔻"
        else:
            rank = "✅"
        m3.append(f"{rank} {disp} {name} : **{count}** apparitions ({pct:.1f}%)")
        m3.append(f"   {bar}")

    m3.append("")

    # Conseil par costume
    max_appear = max(bilan_suit_appearances.values())
    min_appear = min(bilan_suit_appearances.values())
    gap_global_pct = ((max_appear - min_appear) / total * 100) if total > 0 else 0
    rarest = min(ALL_SUITS, key=lambda s: bilan_suit_appearances[s])
    dominant = max(ALL_SUITS, key=lambda s: bilan_suit_appearances[s])

    m3.append("🎯 **Conseil par costume :**")
    for suit in sorted_by_appear[::-1]:
        count = bilan_suit_appearances[suit]
        pct = (count / total * 100) if total > 0 else 0
        name = SUIT_NAME_FR.get(suit, suit)
        disp = SUIT_DISPLAY.get(suit, suit)

        if suit == rarest:
            m3.append(
                f"• 🚨 {disp} **{name}** : SOUS-REPRÉSENTÉ ({pct:.1f}%) "
                f"→ Surveillez-le, il est le plus susceptible de revenir."
            )
        elif pct < 50:
            m3.append(
                f"• ⚠️ {disp} **{name}** : En retrait ({pct:.1f}%) "
                f"→ Gardez-le dans votre radar."
            )
        elif suit == dominant:
            m3.append(
                f"• 🔺 {disp} **{name}** : DOMINANT ({pct:.1f}%) "
                f"→ Sur-représenté, peut ralentir. Moins prioritaire."
            )
        else:
            m3.append(
                f"• 📊 {disp} **{name}** : Fréquence correcte ({pct:.1f}%) "
                f"→ Pas de signal particulier."
            )

    m3.append("")
    d_rarest = SUIT_DISPLAY.get(rarest, rarest)
    d_dominant = SUIT_DISPLAY.get(dominant, dominant)
    n_rarest = SUIT_NAME_FR.get(rarest, rarest)
    n_dominant = SUIT_NAME_FR.get(dominant, dominant)
    m3.append(
        f"📌 **Résumé :** {d_rarest} {n_rarest} est le plus rare ({min_appear}×) vs "
        f"{d_dominant} {n_dominant} le plus fréquent ({max_appear}×) — "
        f"écart global: **{gap_global_pct:.1f}%**"
    )
    if gap_global_pct <= 5:
        m3.append("✅ Jeu relativement équilibré — continuez votre stratégie.")
    elif gap_global_pct <= 10:
        m3.append("⚠️ Légère déséquilibre — surveillez le costume le plus rare.")
    else:
        m3.append("🚨 Déséquilibre notable — le costume le plus rare mérite une attention particulière.")

    # Dérive récente
    n_recent = min(50, len(bilan_game_history))
    if n_recent >= 10:
        m3.append("")
        m3.append(f"📊 _Dérive récente ({n_recent} derniers jeux vs global) :_")
        for suit in ALL_SUITS:
            count_r = recent_50.get(suit, 0)
            pct_r = (count_r / n_recent * 100) if n_recent > 0 else 0
            pct_g = (bilan_suit_appearances[suit] / total * 100) if total > 0 else 0
            delta = pct_r - pct_g
            name = SUIT_NAME_FR.get(suit, suit)
            disp = SUIT_DISPLAY.get(suit, suit)
            if abs(delta) >= 5:
                arrow = "↗️" if delta > 0 else "↘️"
                warn = " — surveiller !" if delta < -10 else ""
                m3.append(
                    f"{disp} {name} : {arrow} {delta:+.1f}% récemment "
                    f"({pct_r:.1f}% sur {n_recent}j vs {pct_g:.1f}% global){warn}"
                )

    messages.append("\n".join(m3))

    # ── MESSAGE 4 : Évolution horaire + conseils ─────────────────────────────
    m4 = []

    if evolution:
        from_l = evolution['from_label']
        to_l = evolution['to_label']
        from_g = evolution['from_game']
        to_g = evolution['to_game']

        m4.append("━━━━━━━━━━━━━━━━━━━━━━━━━━")
        m4.append(f"📉 **ÉVOLUTION DEPUIS {from_l}**")
        m4.append("━━━━━━━━━━━━━━━━━━━━━━━━━━")

        for suit in ALL_SUITS:
            ch = evolution['suit_changes'].get(suit, {})
            delta = ch.get('delta', 0)
            name = SUIT_NAME_FR.get(suit, suit)
            disp = SUIT_DISPLAY.get(suit, suit)
            if abs(delta) >= 1:
                if delta > 2:
                    arrow = "↗️"
                    note = f"en progression 📈"
                elif delta < -2:
                    arrow = "↘️"
                    note = f"baisse à surveiller ⚠️"
                else:
                    arrow = "➡️"
                    note = "stable"
                m4.append(f"  {arrow} {disp} {name} : {delta:+.1f}% — {note}")
            else:
                m4.append(f"  ➡️ {disp} {name} : stable")

        m4.append("")
        m4.append("━━━━━━━━━━━━━━━━━━━━━━━━━━")
        m4.append(f"📊 **VARIATION DES ÉCARTS** ({from_l} → {to_l})")
        m4.append("━━━━━━━━━━━━━━━━━━━━━━━━━━")
        m4.append(f"  Comparaison jeu #{from_g} → #{to_g} :")

        for suit in ALL_SUITS:
            ch = evolution['suit_changes'].get(suit, {})
            pg = ch.get('prev_gap_max', 0)
            cg = ch.get('curr_gap_max', 0)
            gd = ch.get('gap_delta', 0)
            name = SUIT_NAME_FR.get(suit, suit)
            disp = SUIT_DISPLAY.get(suit, suit)

            recorded = bilan_recorded_gaps[suit]
            max_event = max(recorded, key=lambda x: x['gap']) if recorded else None
            loc = f"[#{max_event['start_game']}→#{max_event['end_game']}]" if max_event else ""

            if gd > 0:
                m4.append(f"  {disp} {name} : ↗️ écart max +{gd} → {cg} jeux {loc} — absence qui s'allonge ⚠️")
            elif gd < 0:
                m4.append(f"  {disp} {name} : ↘️ écart max {gd} → {cg} jeux {loc} — amélioration ✅")
            else:
                m4.append(f"  {disp} {name} : ➡️ écart stable à {cg} jeux {loc}")

        m4.append("")

    # Conseils finaux
    m4.append("━━━━━━━━━━━━━━━━━━━━━━━━━━")
    m4.append("💡 **CONSEILS & RECOMMANDATIONS**")
    m4.append("━━━━━━━━━━━━━━━━━━━━━━━━━━")
    m4.append(generate_conseils(current_b, current_bz))

    messages.append("\n".join(m4))

    return messages


# ============================================================================
# FORMATAGE ÉCARTS SEULS
# ============================================================================

def format_ecarts(current_b: int) -> str:
    """Rapport détaillé des écarts par costume."""
    if bilan_total_games == 0:
        return "⏳ Aucune donnée disponible."

    gap_stats = get_gap_stats()
    lines = []
    lines.append("📊 **RAPPORT DES ÉCARTS PAR COSTUME**")
    lines.append(f"🎮 Basé sur {bilan_total_games} jeux | B actuel = {current_b}")
    lines.append("")

    sorted_suits = sorted(ALL_SUITS, key=lambda s: gap_stats[s]['max_ever'], reverse=True)

    for suit in sorted_suits:
        s = gap_stats[suit]
        name = SUIT_NAME_FR.get(suit, suit)
        disp = SUIT_DISPLAY.get(suit, suit)
        curr = s['current']
        max_e = s['max_ever']
        avg = s['avg']
        cnt = s['count']
        r_max = s['recent_max']
        start_g = s['start_game']

        lines.append(f"{'━'*28}")
        lines.append(f"{disp} **{name}**")
        lines.append(f"  📌 Écart actuel : **{curr}** jeux" + (f" depuis #{start_g}" if curr > 0 and start_g > 0 else ""))
        lines.append(f"  🔺 Écart max historique : **{max_e}** jeux")
        lines.append(f"  📊 Écart moyen : {avg} jeux")
        lines.append(f"  📉 Écart max récent : {r_max} jeux")
        lines.append(f"  🔢 Nombre d'épisodes : {cnt}")

        # Détail des 5 derniers écarts
        recorded = bilan_recorded_gaps[suit]
        if recorded:
            lines.append(f"  📋 5 derniers écarts :")
            for ev in recorded[-5:]:
                lines.append(f"     • {ev['gap']} jeux [#{ev['start_game']}→#{ev['end_game']}]")

        # Conseil spécifique
        if curr >= current_b:
            lines.append(f"  ⚡ Seuil B={current_b} atteint → prédiction devrait être active !")
        elif max_e > 0 and avg > 0:
            ratio = curr / avg if avg > 0 else 0
            if ratio >= 1.5:
                lines.append(f"  ⚠️ Manque inhabituel ({ratio:.1f}× la moyenne) → surveiller !")
            elif curr == 0:
                lines.append(f"  ✅ Présent dans le dernier jeu")
        lines.append("")

    return "\n".join(lines)


def reset_bilan():
    """Remet le bilan à zéro."""
    global bilan_total_games, bilan_first_game, bilan_last_game
    bilan_game_history.clear()
    bilan_predictions.clear()
    bilan_hourly_snapshots.clear()
    for suit in ALL_SUITS:
        bilan_gap_events[suit] = []
        bilan_suit_appearances[suit] = 0
        bilan_current_gap[suit] = 0
        bilan_max_gap[suit] = 0
        bilan_gap_start_game[suit] = 0
        bilan_recorded_gaps[suit] = []
    bilan_total_games = 0
    bilan_first_game = 0
    bilan_last_game = 0


# ============================================================================
# HISTORIQUE QUOTIDIEN — SAUVEGARDE ET COMPARAISON J vs J-1
# ============================================================================

yesterday_summary: Optional[Dict] = None


def save_daily_summary(current_b: int, current_bz: int) -> bool:
    """Sauvegarde le résumé de la journée dans un fichier JSON."""
    global yesterday_summary

    pred_stats = get_prediction_stats()
    gap_stats = get_gap_stats()
    now = datetime.now()

    summary = {
        'date': now.strftime('%d/%m/%Y'),
        'datetime': now.strftime('%d/%m/%Y %H:%M'),
        'total_games': bilan_total_games,
        'first_game': bilan_first_game,
        'last_game': bilan_last_game,
        'total_preds': pred_stats['total'],
        'wins': pred_stats['wins'],
        'losses': pred_stats['losses'],
        'win_rate': round(pred_stats['win_rate'], 2),
        'rattrapage': pred_stats['rattrapage'],
        'b_used': current_b,
        'bz_used': current_bz,
        'suit_appearances': {s: bilan_suit_appearances[s] for s in ALL_SUITS},
        'gap_max': {s: bilan_max_gap[s] for s in ALL_SUITS},
        'gap_avg': {s: gap_stats[s]['avg'] for s in ALL_SUITS},
        'by_suit': {
            s: {
                'total': pred_stats['by_suit'].get(s, {}).get('total', 0),
                'wins': pred_stats['by_suit'].get(s, {}).get('wins', 0),
                'win_rate': round(pred_stats['by_suit'].get(s, {}).get('win_rate', 0), 1),
            }
            for s in ALL_SUITS
        },
    }

    try:
        existing = []
        if os.path.exists(DAILY_HISTORY_FILE):
            with open(DAILY_HISTORY_FILE, 'r', encoding='utf-8') as f:
                existing = json.load(f)
            if not isinstance(existing, list):
                existing = []

        existing.append(summary)
        if len(existing) > 30:
            existing = existing[-30:]

        with open(DAILY_HISTORY_FILE, 'w', encoding='utf-8') as f:
            json.dump(existing, f, ensure_ascii=False, indent=2)

        yesterday_summary = summary
        return True
    except Exception as e:
        return False


def load_yesterday_summary() -> Optional[Dict]:
    """Charge le résumé de la journée précédente."""
    global yesterday_summary

    if not os.path.exists(DAILY_HISTORY_FILE):
        return None

    try:
        with open(DAILY_HISTORY_FILE, 'r', encoding='utf-8') as f:
            history = json.load(f)

        if not history or not isinstance(history, list):
            return None

        yesterday_summary = history[-1]
        return yesterday_summary
    except Exception:
        return None


def get_all_daily_history() -> List[Dict]:
    """Retourne l'historique complet des journées sauvegardées."""
    if not os.path.exists(DAILY_HISTORY_FILE):
        return []
    try:
        with open(DAILY_HISTORY_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return []


def format_fin_de_journee_conseil(current_b: int, current_bz: int) -> List[str]:
    """
    Génère le message spécial de fin de journée (jeu 1440).
    Retourne une liste de messages (pour éviter la limite Telegram).
    """
    messages = []
    now = datetime.now()
    pred_stats = get_prediction_stats()
    gap_stats = get_gap_stats()

    # ── MESSAGE 1 : En-tête + bilan final ────────────────────────────────────
    m1 = []
    m1.append("╔══════════════════════════════════════╗")
    m1.append("║   🏁 FIN DE JOURNÉE — JEU N°1440 🏁   ║")
    m1.append("╚══════════════════════════════════════╝")
    m1.append("")
    m1.append(f"📅 **{now.strftime('%A %d %B %Y')}** — {now.strftime('%H:%M')}")
    m1.append("")
    m1.append("🎰 Nous voilà à la fin des jeux de cette journée.")
    m1.append("⏳ Une nouvelle session de jeux va bientôt commencer par le **numéro 1**.")
    m1.append("")
    m1.append("━━━━━━━━━━━━━━━━━━━━━━━━━━")
    m1.append("📊 **BILAN COMPLET DE LA JOURNÉE**")
    m1.append(f"Jeux analysés : **{bilan_total_games}** (#{bilan_first_game} → #{bilan_last_game})")
    m1.append("━━━━━━━━━━━━━━━━━━━━━━━━━━")
    m1.append("")

    total_preds = pred_stats['total']
    if total_preds > 0:
        m1.append(f"🎯 Prédictions : **{total_preds}** | ✅ Gagnées : **{pred_stats['wins']}** | ❌ Perdues : **{pred_stats['losses']}**")
        m1.append(f"🏆 Taux de réussite : **{pred_stats['win_rate']:.1f}%**")
        m1.append("")

        r = pred_stats['rattrapage']
        r_total = sum(r.values())
        if r_total > 0:
            m1.append("📊 Distribution des gains :")
            for level, label in [(0, "Direct R0"), (1, "Rattrapage R1"), (2, "Rattrapage R2"), (3, "Rattrapage R3")]:
                count = r.get(level, 0)
                pct = (count / r_total * 100) if r_total > 0 else 0
                bar = "🟩" * round(pct / 10) + "⬜" * (10 - round(pct / 10))
                m1.append(f"  {bar} {label} : {count} ({pct:.0f}%)")
        m1.append("")

        m1.append("🎯 Par costume :")
        for suit in ALL_SUITS:
            bs = pred_stats['by_suit'].get(suit, {})
            if bs.get('total', 0) > 0:
                name = SUIT_NAME_FR.get(suit, suit)
                disp = SUIT_DISPLAY.get(suit, suit)
                m1.append(f"  {disp} {name} : {bs['wins']}/{bs['total']} ({bs['win_rate']:.0f}%)")
    else:
        m1.append("🎯 Aucune prédiction enregistrée aujourd'hui.")

    messages.append("\n".join(m1))

    # ── MESSAGE 2 : Analyse des costumes + écarts ─────────────────────────────
    m2 = []
    m2.append("━━━━━━━━━━━━━━━━━━━━━━━━━━")
    m2.append("🃏 **ANALYSE DES COSTUMES — JOURNÉE ENTIÈRE**")
    m2.append("━━━━━━━━━━━━━━━━━━━━━━━━━━")
    m2.append("")

    total = bilan_total_games
    sorted_by_appear = sorted(ALL_SUITS, key=lambda s: bilan_suit_appearances[s], reverse=True)

    for suit in sorted_by_appear:
        count = bilan_suit_appearances[suit]
        pct = (count / total * 100) if total > 0 else 0
        name = SUIT_NAME_FR.get(suit, suit)
        disp = SUIT_DISPLAY.get(suit, suit)
        s = gap_stats[suit]
        max_e = s['max_ever']
        avg = s['avg']
        cnt = s['count']
        filled = round(pct / 5)
        bar = "🟦" * filled + "⬜" * (20 - filled)
        m2.append(f"**{disp} {name}** : {count} apparitions ({pct:.1f}%)")
        m2.append(f"  {bar}")
        m2.append(f"  📊 Écart max: **{max_e}** | Écart moy: {avg} | Épisodes: {cnt}")
        m2.append("")

    rarest = min(ALL_SUITS, key=lambda s: bilan_suit_appearances[s])
    dominant = max(ALL_SUITS, key=lambda s: bilan_suit_appearances[s])
    d_rarest = SUIT_DISPLAY.get(rarest, rarest)
    d_dominant = SUIT_DISPLAY.get(dominant, dominant)
    n_rarest = SUIT_NAME_FR.get(rarest, rarest)
    n_dominant = SUIT_NAME_FR.get(dominant, dominant)
    m2.append(f"🔻 Plus rare : **{d_rarest} {n_rarest}** ({bilan_suit_appearances[rarest]}×)")
    m2.append(f"🔺 Dominant  : **{d_dominant} {n_dominant}** ({bilan_suit_appearances[dominant]}×)")

    messages.append("\n".join(m2))

    # ── MESSAGE 3 : Comparaison avec hier ────────────────────────────────────
    yesterday = load_yesterday_summary()
    if yesterday:
        m3 = []
        m3.append("━━━━━━━━━━━━━━━━━━━━━━━━━━")
        m3.append(f"📅 **COMPARAISON HIER ({yesterday.get('date','?')}) vs AUJOURD'HUI**")
        m3.append("━━━━━━━━━━━━━━━━━━━━━━━━━━")
        m3.append("")

        wr_today = pred_stats['win_rate']
        wr_yest = yesterday.get('win_rate', 0)
        wr_delta = wr_today - wr_yest
        wr_arrow = "↗️" if wr_delta > 0 else ("↘️" if wr_delta < 0 else "➡️")
        m3.append(f"🏆 **Taux de réussite :**")
        m3.append(f"  Hier : {wr_yest:.1f}% → Aujourd'hui : {wr_today:.1f}% {wr_arrow} ({wr_delta:+.1f}%)")
        m3.append("")

        m3.append(f"🎯 **Prédictions :**")
        p_yest = yesterday.get('total_preds', 0)
        p_today = total_preds
        m3.append(f"  Hier : {p_yest} prédictions | Aujourd'hui : {p_today} prédictions")
        m3.append("")

        m3.append(f"🃏 **Fréquences des costumes :**")
        yest_appear = yesterday.get('suit_appearances', {})
        yest_total = yesterday.get('total_games', 1)
        for suit in ALL_SUITS:
            name = SUIT_NAME_FR.get(suit, suit)
            disp = SUIT_DISPLAY.get(suit, suit)
            pct_t = (bilan_suit_appearances[suit] / total * 100) if total > 0 else 0
            pct_y = (yest_appear.get(suit, 0) / yest_total * 100) if yest_total > 0 else 0
            delta = pct_t - pct_y
            arrow = "↗️" if delta > 1 else ("↘️" if delta < -1 else "➡️")
            m3.append(f"  {disp} {name} : Hier {pct_y:.1f}% → Aujourd'hui {pct_t:.1f}% {arrow} ({delta:+.1f}%)")

        m3.append("")

        m3.append(f"📊 **Écarts max par costume :**")
        yest_gaps = yesterday.get('gap_max', {})
        for suit in ALL_SUITS:
            name = SUIT_NAME_FR.get(suit, suit)
            disp = SUIT_DISPLAY.get(suit, suit)
            g_today = bilan_max_gap[suit]
            g_yest = yest_gaps.get(suit, 0)
            delta = g_today - g_yest
            arrow = "⚠️↗️" if delta > 2 else ("✅↘️" if delta < 0 else "➡️")
            m3.append(f"  {disp} {name} : Hier {g_yest} → Aujourd'hui {g_today} {arrow}")

        messages.append("\n".join(m3))

    # ── MESSAGE 4 : Conseils pour demain ─────────────────────────────────────
    m4 = []
    m4.append("━━━━━━━━━━━━━━━━━━━━━━━━━━")
    m4.append("💡 **CONSEILS POUR LA PROCHAINE SESSION**")
    m4.append("━━━━━━━━━━━━━━━━━━━━━━━━━━")
    m4.append("")

    all_avg_gaps = {s: gap_stats[s]['avg'] for s in ALL_SUITS}
    overall_avg = sum(all_avg_gaps.values()) / 4 if any(v > 0 for v in all_avg_gaps.values()) else 0
    suggested_b = max(2, min(8, round(overall_avg * 0.8))) if overall_avg > 0 else current_b

    wr = pred_stats['win_rate']

    if total_preds >= 5:
        r0 = pred_stats['rattrapage'].get(0, 0)
        r_total2 = sum(pred_stats['rattrapage'].values())
        r0_pct = (r0 / r_total2 * 100) if r_total2 > 0 else 0
        r12_pct = ((pred_stats['rattrapage'].get(1, 0) + pred_stats['rattrapage'].get(2, 0)) / r_total2 * 100) if r_total2 > 0 else 0

        if wr >= 70 and r0_pct >= 50:
            m4.append(f"✅ **Excellente journée !** {wr:.0f}% de réussite dont {r0_pct:.0f}% directs.")
            m4.append(f"→ Maintenez **B={current_b}** et **Bz={current_bz}** pour demain.")
        elif wr < 50 and overall_avg > current_b:
            m4.append(f"⚠️ Journée difficile ({wr:.0f}%). L'écart moyen ({overall_avg:.1f}) dépasse B={current_b}.")
            m4.append(f"→ 💡 Recommandation : augmentez B demain")
            m4.append(f"   Commande : `/compteur2 b {suggested_b}`")
        elif wr < 50:
            new_b = max(2, current_b - 1)
            m4.append(f"⚠️ Journée difficile ({wr:.0f}%). Essayez d'anticiper plus tôt.")
            m4.append(f"→ 💡 Recommandation : `/compteur2 b {new_b}`")
        elif r12_pct > 40:
            new_b = max(2, current_b - 1)
            m4.append(f"📊 Beaucoup de rattrapages R1/R2 ({r12_pct:.0f}%). Signal tardif.")
            m4.append(f"→ 💡 Essayez : `/compteur2 b {new_b}`")
        else:
            m4.append(f"📊 Bonne journée ({wr:.0f}%). Configuration correcte.")
            m4.append(f"→ Continuez avec **B={current_b}** et **Bz={current_bz}**.")

        m4.append("")

        rarest_suit = min(ALL_SUITS, key=lambda s: bilan_suit_appearances[s])
        rarest_disp = SUIT_DISPLAY.get(rarest_suit, rarest_suit)
        rarest_name = SUIT_NAME_FR.get(rarest_suit, rarest_suit)
        rarest_max = gap_stats[rarest_suit]['max_ever']
        m4.append(f"🔭 **Costume à surveiller demain :** {rarest_disp} {rarest_name}")
        m4.append(f"   Le plus rare aujourd'hui ({bilan_suit_appearances[rarest_suit]}×) avec un écart max de {rarest_max} jeux.")
        m4.append(f"   Restez attentif à ce costume en début de session.")
    else:
        m4.append("⏳ Pas assez de prédictions pour des conseils précis.")
        m4.append("→ Laissez le bot tourner dès le début de la prochaine session.")

    m4.append("")
    m4.append("━━━━━━━━━━━━━━━━━━━━━━━━━━")
    m4.append("🔄 **Le bot va maintenant remettre tous les compteurs à zéro.**")
    m4.append("📦 Les données de cette journée sont **sauvegardées** pour la comparaison de demain.")
    m4.append("🚀 Bonne chance pour la prochaine session !")
    m4.append("━━━━━━━━━━━━━━━━━━━━━━━━━━")
    m4.append("🤖 **Baccarat AI** — By Sossou Kouamé Appolinaire")

    messages.append("\n".join(m4))

    return messages
