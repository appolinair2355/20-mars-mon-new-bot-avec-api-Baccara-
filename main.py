import os
import asyncio
import logging
import sys
import random
from typing import List, Optional, Dict
from datetime import datetime, timedelta
from telethon import TelegramClient, events
from telethon.sessions import StringSession
from telethon.errors import ChatWriteForbiddenError, UserBannedInChannelError
from aiohttp import web

from config import (
    API_ID, API_HASH, BOT_TOKEN, ADMIN_ID,
    PREDICTION_CHANNEL_ID, PORT, API_POLL_INTERVAL,
    ALL_SUITS, SUIT_DISPLAY, SUIT_DISPLAY_FULL, SUIT_NAME_FR, SUIT_INVERSE,
    COMPTEUR2_ACTIVE, COMPTEUR2_B,
    COMPTEUR5_ACTIVE, COMPTEUR5_BZ,
    PREDICTION_TIMEOUT_MINUTES,
)
from utils import get_latest_results
from bilan import (
    update_bilan, add_bilan_prediction, reset_bilan,
    format_bilan_complet, format_ecarts, generate_conseils,
    save_daily_summary, load_yesterday_summary,
    format_fin_de_journee_conseil, END_OF_DAY_GAME
)

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[logging.StreamHandler(sys.stdout)]
)
logger = logging.getLogger(__name__)

if not API_ID or API_ID == 0:
    logger.error("API_ID manquant")
    exit(1)
if not API_HASH:
    logger.error("API_HASH manquant")
    exit(1)
if not BOT_TOKEN:
    logger.error("BOT_TOKEN manquant")
    exit(1)

# ============================================================================
# VARIABLES GLOBALES
# ============================================================================

client = None
prediction_channel_ok = False
current_game_number = 0
last_prediction_time: Optional[datetime] = None
pending_predictions: Dict[int, dict] = {}
prediction_history: List[Dict] = []
MAX_HISTORY_SIZE = 100
api_results_cache: Dict[int, dict] = {}
player_processed_games: set = set()
last_predicted_game_number: int = 0

# ============================================================================
# SYSTÈME DE PAUSE PAR CYCLE
# ============================================================================

pause_active = False
pause_counter = 0
pause_cycle_index = 0
pause_message_id = None
pause_end_time = None
pause_task = None

PAUSE_CYCLE = [3, 5, 4]
PREDICTIONS_BEFORE_PAUSE = 4

# ============================================================================
# SYSTÈME DE BILAN AUTOMATIQUE
# ============================================================================

autobilan_interval_minutes: int = 0       # 0 = désactivé
autobilan_task = None
autobilan_last_sent: Optional[datetime] = None
ADMIN_NAME = "Sossou Kouamé Appolinaire"

# ============================================================================
# FIN DE JOURNÉE (jeu 1440)
# ============================================================================

end_of_day_processed: set = set()        # jours déjà traités (évite doublons)

# ============================================================================
# DÉTAILS DERNIÈRE PRÉDICTION (pour /explication)
# ============================================================================

last_prediction_details: Optional[Dict] = None   # contexte complet de la dernière prédiction
prediction_explanations: List[Dict] = []          # historique des 20 dernières (pour /explication)

RESUME_EXPRESSIONS = [
    # Expressions classiques
    "🎉 Bingo ! Les prédictions reprennent ! Bot créé par Sossou Kouamé",
    "🚀 C'est reparti mon kiki ! Sossou Kouamé vous présente la suite",
    "🎰 La pause est finie, le jeu continue ! By Sossou Kouamé",
    "🔥 De retour en action ! Bot by Sossou Kouamé",
    "⚡ Énergie rechargée à 100% ! Sossou Kouamé au rapport",
    "🎯 Viser juste, viser fort ! Les prédictions reprennent - Sossou Kouamé",
    "🌟 Le spectacle continue ! Bot Telegram de Sossou Kouamé",
    "💫 Et c'est reparti pour un tour ! Sossou Kouamé vous souhaite bonne chance",
    "🎊 Fin de la sieste, début des gains ! By Sossou Kouamé",
    "⏰ L'heure de prédire a sonné ! Sossou Kouamé est de retour",
    "🍀 La chance sourit aux audacieux ! Reprise par Sossou Kouamé",
    "🎵 Tadam ! Les prédictions sont de retour - Sossou Kouamé",
    "🌈 Arc-en-ciel de victoires en vue ! Bot by Sossou Kouamé",
    "🎖️ Médaille de la patience décernée ! Reprise Sossou Kouamé",
    "🚀 Décollage immédiat ! Sossou Kouamé aux commandes",
    "🎩 Abracadabra ! Les prédictions réapparaissent - By Sossou Kouamé",
    "🔮 La boule de cristal est de nouveau claire ! Sossou Kouamé",
    "⚔️ À l'attaque ! Le bot de Sossou Kouamé reprend du service",
    "🎰 Jackpot en approche ! Sossou Kouamé vous y mène",
    "🌟 Étoile filante de prédictions ! Sossou Kouamé fait le show",
    # Expressions touchantes et émotionnelles
    "💖 Vous avez attendu avec foi... Cette foi va être récompensée ! Sossou Kouamé veille sur vous 🙏",
    "🌺 Chaque pause cache une victoire qui vient. Restez fort, les prédictions reprennent ! 💪",
    "🕊️ La tempête est passée, le calme revient avec les gains. Sossou Kouamé est là pour vous !",
    "💎 Les diamants se forment sous pression. Vous avez attendu, maintenant récoltez ! By Sossou Kouamé",
    "🌅 Après chaque nuit vient l'aurore des victoires ! Les prédictions brillent à nouveau ✨",
    "🤝 Vous n'êtes jamais seul dans ce combat. Sossou Kouamé reprend les prédictions pour vous !",
    "🙌 La récompense de la patience, c'est la victoire ! C'est votre moment - By Sossou Kouamé",
    "💝 Je reviens avec tout mon cœur pour vous guider vers les gains ! Sossou Kouamé est là 🔥",
    "🌻 Comme le soleil qui revient après la pluie, les prédictions illuminent votre chemin ! ☀️",
    "🦁 Le lion se repose, mais il revient plus fort que jamais ! Sossou Kouamé rugit à nouveau 🔥",
    "🌠 Chaque étoile mérite son moment de gloire. Le vôtre commence maintenant ! By Sossou Kouamé",
    "💫 La patience est la mère de la fortune. Vous avez attendu, maintenant c'est votre tour ! 🏆",
    "🎗️ Merci de votre fidélité et confiance. Cette reprise est pour vous ! Sossou Kouamé vous aime 💖",
    "🔑 La clé du succès, c'est de ne jamais lâcher. Et vous êtes là ! Prédictions reprennent 🚀",
    "🌍 Ensemble, on ira loin ! Sossou Kouamé reprend le volant pour vous mener à la victoire 🏅",
    "💪 Votre persévérance mérite une récompense. Les prédictions sont de retour, c'est votre heure !",
    "🎆 Le feu d'artifice des victoires commence maintenant ! Sossou Kouamé allume la mèche 🔥",
    "🛡️ J'étais en veille pour mieux vous protéger. De retour plus vigilant que jamais ! By Sossou Kouamé",
    "🌹 Une rose après la tempête... Les prédictions reviennent avec amour ! Sossou Kouamé 💖",
    "⭐ Vous brillez par votre patience. Maintenant, brillez par vos gains ! Sossou Kouamé 🌟",
    "🎼 La musique des victoires reprend ! Sossou Kouamé dirige l'orchestre pour vous 🎶",
    "🏋️ La pause était un entraînement. Maintenant place aux performances ! By Sossou Kouamé 💪",
    "🌊 Surfez sur la vague des prédictions ! Sossou Kouamé vous tient la planche 🏄",
    "🦅 L'aigle s'est reposé pour mieux voler haut. Les prédictions reprennent leur envol ! 🚀",
    "💡 L'idée brillante du jour : restez et gagnez ! Sossou Kouamé éclaire votre chemin 💫",
    "🎭 Le rideau se lève à nouveau ! Le grand spectacle des gains reprend - Sossou Kouamé 🌟",
    "🍃 Après le repos vient la force. Prédictions fraîches et puissantes ! By Sossou Kouamé 🔥",
    "💰 Les coffres sont prêts à s'ouvrir ! Sossou Kouamé a la combinaison secrète 🔑",
    "🌙 La nuit a été belle, mais l'aube des gains est encore plus belle ! Sossou Kouamé ☀️",
    "🤲 Je tends la main vers vous avec les meilleures prédictions du moment ! Sossou Kouamé 🎯",
    "🎁 La pause était un cadeau de repos. Maintenant voici le cadeau des victoires ! By Sossou Kouamé",
    "🌟 Votre étoile ne s'éteint jamais ! Sossou Kouamé la rallume avec les prédictions ⭐",
    "🔥 Le feu sacré des prédictions ne s'éteint jamais ! Il reprend plus intense ! Sossou Kouamé",
    "🏆 Les champions reviennent toujours ! Et le champion des prédictions est là ! By Sossou Kouamé",
    "💯 100% dévoué, 100% de retour, 100% pour votre succès ! Sossou Kouamé aux commandes 🎯",
]

# ============================================================================
# COMPTEUR2 - Absences consécutives
# ============================================================================

compteur2_active = COMPTEUR2_ACTIVE
compteur2_b = COMPTEUR2_B
compteur2_absences: Dict[str, int] = {suit: 0 for suit in ALL_SUITS}
compteur2_last_game = 0
compteur2_last_seen: Dict[str, int] = {suit: 0 for suit in ALL_SUITS}
compteur2_processed_games: set = set()

attente_mode = False
attente_locked = False

# ============================================================================
# COMPTEUR5 - Présences consécutives (contraire du Compteur2)
# ============================================================================

compteur5_active = COMPTEUR5_ACTIVE
compteur5_bz = COMPTEUR5_BZ
compteur5_presences: Dict[str, int] = {suit: 0 for suit in ALL_SUITS}
compteur5_last_seen: Dict[str, int] = {suit: 0 for suit in ALL_SUITS}
compteur5_processed_games: set = set()
compteur5_last_game = 0

# ============================================================================
# UTILITAIRES - Costumes
# ============================================================================

def normalize_suit(suit_emoji: str) -> str:
    return suit_emoji.replace('\ufe0f', '').replace('❤', '♥')

def player_suits_from_cards(player_cards: list) -> List[str]:
    suits = set()
    for card in player_cards:
        raw = card.get('S', '')
        normalized = normalize_suit(raw)
        if normalized in ALL_SUITS:
            suits.add(normalized)
    return list(suits)

# ============================================================================
# UTILITAIRES - Canaux
# ============================================================================

def normalize_channel_id(channel_id) -> Optional[int]:
    if not channel_id:
        return None
    s = str(channel_id)
    if s.startswith('-100'):
        return int(s)
    if s.startswith('-'):
        return int(s)
    return int(f"-100{s}")

async def resolve_channel(entity_id):
    try:
        if not entity_id:
            return None
        normalized = normalize_channel_id(entity_id)
        entity = await client.get_entity(normalized)
        return entity
    except Exception as e:
        logger.error(f"❌ Impossible de résoudre le canal {entity_id}: {e}")
        return None

# ============================================================================
# SYSTÈME DE PAUSE - FORMAT DES MESSAGES
# ============================================================================

def format_pause_message(duration_min: int, remaining_seconds: int) -> str:
    if remaining_seconds <= 0:
        return (
            "⏸️ PAUSE TERMINÉE\n\n"
            "✅ Fin de la pause\n"
            "🔄 Préparation de la reprise...\n\n"
            "🤖 Baccarat AI"
        )

    minutes = remaining_seconds // 60
    seconds = remaining_seconds % 60

    return (
        "⏸️ PAUSE ACTIVE\n\n"
        f"🕐 Durée: {duration_min} minutes\n"
        f"⏳ Temps restant: {minutes}:{seconds:02d}\n\n"
        "🤖 Baccarat AI"
    )

def format_resume_message() -> str:
    return random.choice(RESUME_EXPRESSIONS)

async def update_pause_message(duration_min: int, remaining_seconds: int):
    global pause_message_id, pause_active

    if not pause_active or not pause_message_id:
        return

    try:
        prediction_entity = await resolve_channel(PREDICTION_CHANNEL_ID)
        if not prediction_entity:
            return
        display_seconds = max(0, remaining_seconds)
        msg = format_pause_message(duration_min, display_seconds)
        await client.edit_message(prediction_entity, pause_message_id, msg)
    except Exception as e:
        logger.error(f"❌ Erreur mise à jour pause: {e}")

async def pause_countdown_task(duration_min: int):
    """Tâche qui met à jour le message de pause chaque seconde."""
    global pause_active, pause_message_id

    total_seconds = duration_min * 60

    for i in range(total_seconds, 0, -1):
        if not pause_active:
            logger.info("⏸️ Pause annulée manuellement")
            return
        await update_pause_message(duration_min, i)
        await asyncio.sleep(1)

    if pause_active:
        logger.info("⏸️ Temps écoulé, fin de pause automatique")
        await end_pause()

async def start_pause():
    """Démarre une pause."""
    global pause_active, pause_counter, pause_cycle_index
    global pause_message_id, pause_end_time, pause_task

    if pause_active:
        logger.warning("⏸️ Pause déjà active")
        return

    if pending_predictions:
        logger.warning(f"⏸️ start_pause: {len(pending_predictions)} prédiction(s) encore active(s), pause reportée")
        return

    duration = PAUSE_CYCLE[pause_cycle_index % len(PAUSE_CYCLE)]

    pause_active = True
    pause_end_time = datetime.now() + timedelta(minutes=duration)

    try:
        prediction_entity = await resolve_channel(PREDICTION_CHANNEL_ID)
        if prediction_entity:
            msg = format_pause_message(duration, duration * 60)
            sent = await client.send_message(prediction_entity, msg)
            pause_message_id = sent.id
            pause_task = asyncio.create_task(pause_countdown_task(duration))
            logger.info(f"⏸️ PAUSE DÉMARRÉE: {duration} min (cycle index: {pause_cycle_index})")
    except Exception as e:
        logger.error(f"❌ Erreur démarrage pause: {e}")
        pause_active = False

async def end_pause():
    """Termine la pause et envoie le message de reprise."""
    global pause_active, pause_counter, pause_cycle_index
    global pause_message_id, pause_end_time, pause_task

    if not pause_active:
        return

    pause_active = False
    pause_counter = 0
    pause_cycle_index += 1
    pause_end_time = None

    if pause_task and not pause_task.done():
        pause_task.cancel()
        try:
            await pause_task
        except asyncio.CancelledError:
            pass

    try:
        prediction_entity = await resolve_channel(PREDICTION_CHANNEL_ID)
        if prediction_entity and pause_message_id:
            resume_msg = format_resume_message()
            await client.edit_message(
                prediction_entity,
                pause_message_id,
                f"✅ **PAUSE TERMINÉE**\n\n{resume_msg}",
                parse_mode='markdown'
            )
            logger.info(f"▶️ PAUSE TERMINÉE - Reprise avec: {resume_msg[:50]}...")
            pause_message_id = None
    except Exception as e:
        logger.error(f"❌ Erreur fin pause: {e}")

def increment_pause_counter():
    """Incrémente le compteur de pause. Retourne True si le seuil est atteint."""
    global pause_counter, pause_active

    if pause_active:
        return False

    pause_counter += 1
    logger.info(f"⏸️ Compteur pause: {pause_counter}/{PREDICTIONS_BEFORE_PAUSE}")

    if pause_counter >= PREDICTIONS_BEFORE_PAUSE:
        logger.info("⏸️ Seuil atteint, pause programmée après vérification")
        return True

    return False

# ============================================================================
# FORMAT DES MESSAGES DE PRÉDICTION (style fichier de référence)
# ============================================================================

def format_prediction_message(game_number: int, suit: str, status: str = 'en_cours',
                               current_check: int = None, verified_games: List[int] = None,
                               rattrapage: int = 0,
                               compteur5_mode: str = 'inverse',
                               triggered_by: str = '') -> str:
    suit_display_short = SUIT_DISPLAY.get(suit, suit)
    suit_display_full = SUIT_DISPLAY_FULL.get(suit, suit_display_short)

    if status == 'en_cours':
        verif_parts = []
        for i in range(4):  # 4 slots : R0, R1, R2, R3
            check_num = game_number + i
            if verified_games and check_num in verified_games:
                continue  # numéro vérifié → disparaît
            if current_check == check_num:
                verif_parts.append(f"🔵{check_num}")
            else:
                verif_parts.append(f"⬜{check_num}")

        verif_line = " | ".join(verif_parts)

        return (
            f"🎰 𝐁𝐀𝐂𝐂𝐀𝐑𝐀 🎲: #{game_number}\n"
            f"🎯 Couleur: {suit_display_full}\n"
            f"📊 Statut: En cours ⏳\n"
            f"🔍 Vérification: {verif_line}"
        )

    elif status == 'gagne':
        header = f"🏆 PRÉDICTION #{game_number}"

        emoji_map = {0: "0️⃣", 1: "1️⃣", 2: "2️⃣", 3: "3️⃣"}
        emoji = emoji_map.get(rattrapage, f"{rattrapage}")
        status_text = f"✅{emoji} GAGNÉ"

        return (
            f"{header}\n\n"
            f"🎯 Couleur: {suit_display_full}\n"
            f"✅ Statut: {status_text}"
        )

    elif status == 'perdu':
        return (
            f"🏆 PRÉDICTION #{game_number}\n\n"
            f"🎯 Couleur: {suit_display_full}\n"
            f"✅ Statut: PERDU ❌"
        )

    return ""

# ============================================================================
# HISTORIQUE DES PRÉDICTIONS
# ============================================================================

def add_prediction_to_history(game_number: int, suit: str, triggered_by_suit: str,
                               compteur5_mode: str = 'inverse'):
    global prediction_history
    prediction_history.insert(0, {
        'predicted_game': game_number,
        'suit': suit,
        'triggered_by': triggered_by_suit,
        'compteur5_mode': compteur5_mode,
        'predicted_at': datetime.now(),
        'status': 'en_cours',
        'result_game': None,
        'silent': attente_mode,
    })
    if len(prediction_history) > MAX_HISTORY_SIZE:
        prediction_history = prediction_history[:MAX_HISTORY_SIZE]

def update_prediction_history_status(game_number: int, suit: str, status: str, result_game: int):
    for pred in prediction_history:
        if pred['predicted_game'] == game_number and pred['suit'] == suit:
            pred['status'] = status
            pred['result_game'] = result_game
            break

# ============================================================================
# COMPTEUR5 - Logique (présences consécutives)
# ============================================================================

def update_compteur5(game_number: int, player_suits: List[str]):
    """Met à jour Compteur5 : compte les présences consécutives par costume."""
    global compteur5_presences, compteur5_last_game, compteur5_last_seen, compteur5_processed_games

    if game_number in compteur5_processed_games:
        return

    compteur5_processed_games.add(game_number)
    if len(compteur5_processed_games) > 200:
        oldest = min(compteur5_processed_games)
        compteur5_processed_games.discard(oldest)

    compteur5_last_game = game_number

    for suit in ALL_SUITS:
        last_seen = compteur5_last_seen.get(suit, 0)

        if suit in player_suits:
            if last_seen == 0 or game_number == last_seen + 1:
                compteur5_presences[suit] += 1
            else:
                logger.info(
                    f"📈 Compteur5 {suit}: jeu #{game_number} non-consécutif "
                    f"(précédent #{last_seen}) → compteur remis à 1"
                )
                compteur5_presences[suit] = 1
            compteur5_last_seen[suit] = game_number
            logger.info(f"📈 Compteur5 {suit}: présence consécutive {compteur5_presences[suit]} (jeu #{game_number})")
        else:
            if compteur5_presences[suit] > 0:
                logger.info(f"🔄 Compteur5 {suit}: reset (absent au jeu #{game_number})")
            compteur5_presences[suit] = 0
            compteur5_last_seen[suit] = game_number

def compteur5_decision(absent_suit: str) -> str:
    """
    Quand Compteur2 veut agir sur le costume absent_suit (absent B fois) :
    - Si INVERSE(absent_suit) présent <= 1 fois → 'inverse' (prédire INVERSE)
    - Si INVERSE(absent_suit) présent >= 2 fois (dont >= Bz) → 'manque' (prédire absent_suit)
    """
    global compteur5_presences, compteur5_bz

    inv = SUIT_INVERSE.get(absent_suit, absent_suit)
    comp5_inv = compteur5_presences.get(inv, 0)

    if comp5_inv <= 1:
        logger.info(
            f"🎯 Compteur5: {SUIT_DISPLAY.get(inv, inv)} présent {comp5_inv}x "
            f"(<= 1) → INVERSE ({SUIT_DISPLAY.get(inv, inv)})"
        )
        return 'inverse'
    else:
        logger.info(
            f"🎯 Compteur5: {SUIT_DISPLAY.get(inv, inv)} présent {comp5_inv}x "
            f"(>= 2) → MANQUE ({SUIT_DISPLAY.get(absent_suit, absent_suit)})"
        )
        return 'manque'

def get_compteur5_status_text() -> str:
    status = "✅ ON" if compteur5_active else "❌ OFF"
    last_game_str = f"#{compteur5_last_game}" if compteur5_last_game else "Aucun"

    lines = [
        f"📈 Compteur5: {status} | Bz={compteur5_bz}",
        f"🎮 Dernier jeu: {last_game_str}",
        "",
        "Présences consécutives (cartes joueur):",
    ]

    for suit in ALL_SUITS:
        count = compteur5_presences.get(suit, 0)
        filled = '█' * count
        empty = '░' * max(0, compteur5_bz - count)
        bar = f"[{filled}{empty}]"
        display = SUIT_DISPLAY.get(suit, suit)
        lines.append(f"{display} : {bar} {count}/{compteur5_bz}")

    return "\n".join(lines)

# ============================================================================
# COMPTEUR2 - Status
# ============================================================================

def get_compteur2_status_text() -> str:
    status = "✅ ON" if compteur2_active else "❌ OFF"
    last_game_str = f"#{compteur2_last_game}" if compteur2_last_game else "Aucun"

    lines = [
        f"📊 Compteur2: {status} | B={compteur2_b}",
        f"🎮 Dernier jeu reçu: {last_game_str}",
        "",
        "Progression des absences (cartes joueur):",
    ]

    for suit in ALL_SUITS:
        count = compteur2_absences.get(suit, 0)
        filled = '█' * count
        empty = '░' * max(0, compteur2_b - count)
        bar = f"[{filled}{empty}]"
        display = SUIT_DISPLAY.get(suit, suit)
        lines.append(f"{display} : {bar} {count}/{compteur2_b}")

    if attente_mode:
        attente_status = "🔒 Verrouillé (attend PERDU)" if attente_locked else "🔓 Prêt"
        lines.append(f"\n🕐 Mode Attente: ✅ ON | {attente_status}")
    else:
        lines.append(f"\n🕐 Mode Attente: ❌ OFF")

    return "\n".join(lines)

# ============================================================================
# ENVOI ET MISE À JOUR DES PRÉDICTIONS
# ============================================================================

async def send_prediction(game_number: int, suit: str, triggered_by_suit: str,
                          compteur5_mode: str = 'inverse') -> Optional[int]:
    """Envoie une prédiction au canal."""
    global last_prediction_time, attente_locked, pause_active, pause_counter, last_predicted_game_number

    if pause_active:
        logger.info(f"⏸️ En pause, prédiction #{game_number} non envoyée")
        return None

    if not PREDICTION_CHANNEL_ID:
        logger.error("❌ PREDICTION_CHANNEL_ID non configuré")
        return None

    if game_number in pending_predictions:
        logger.warning(f"⚠️ #{game_number} déjà dans pending_predictions, envoi annulé")
        return None

    # Attendre que toutes les vérifications soient terminées avant d'envoyer une nouvelle prédiction
    if pending_predictions:
        logger.info(
            f"⏳ Prédiction #{game_number} ignorée: "
            f"{len(pending_predictions)} prédiction(s) en attente de vérification"
        )
        return None

    # Vérifier l'écart minimum de 2 entre les numéros de prédiction
    if last_predicted_game_number > 0:
        gap = game_number - last_predicted_game_number
        if gap < 2:
            logger.info(
                f"⛔ Prédiction #{game_number} ignorée: écart insuffisant "
                f"(dernier prédit=#{last_predicted_game_number}, écart={gap} < 2)"
            )
            return None

    prediction_entity = await resolve_channel(PREDICTION_CHANNEL_ID)
    if not prediction_entity:
        logger.error(f"❌ Canal prédiction inaccessible: {PREDICTION_CHANNEL_ID}")
        return None

    msg = format_prediction_message(
        game_number, suit, 'en_cours',
        current_check=game_number,
        verified_games=[]
    )

    try:
        sent = await client.send_message(prediction_entity, msg)
        last_prediction_time = datetime.now()
        last_predicted_game_number = game_number

        pending_predictions[game_number] = {
            'suit': suit,
            'triggered_by': triggered_by_suit,
            'compteur5_mode': compteur5_mode,
            'message_id': sent.id,
            'status': 'en_cours',
            'awaiting_rattrapage': 0,
            'verified_games': [],
            'current_check': game_number,
            'sent_time': datetime.now(),
        }

        add_prediction_to_history(game_number, suit, triggered_by_suit, compteur5_mode)

        if attente_mode:
            attente_locked = True

        logger.info(
            f"✅ Prédiction envoyée: #{game_number} {suit} "
            f"(C2: absent {triggered_by_suit} {compteur2_b}x | C5: {compteur5_mode.upper()})"
        )

        # Incrémenter compteur pause
        need_pause = increment_pause_counter()
        if need_pause:
            logger.info(f"⏸️ La {PREDICTIONS_BEFORE_PAUSE}ème prédiction va déclencher la pause après vérification")

        return sent.id

    except ChatWriteForbiddenError:
        logger.error(f"❌ Pas la permission d'écrire dans le canal {PREDICTION_CHANNEL_ID}")
        return None
    except UserBannedInChannelError:
        logger.error(f"❌ Bot banni du canal {PREDICTION_CHANNEL_ID}")
        return None
    except Exception as e:
        logger.error(f"❌ Erreur envoi prédiction: {e}")
        return None

async def update_prediction_progress(game_number: int, current_check: int):
    """Met à jour l'affichage de la progression de vérification."""
    if game_number not in pending_predictions:
        return

    pred = pending_predictions[game_number]
    suit = pred['suit']
    msg_id = pred['message_id']
    verified_games = pred.get('verified_games', [])
    pred['current_check'] = current_check

    msg = format_prediction_message(
        game_number, suit, 'en_cours',
        current_check=current_check,
        verified_games=verified_games
    )

    try:
        prediction_entity = await resolve_channel(PREDICTION_CHANNEL_ID)
        if prediction_entity:
            await client.edit_message(prediction_entity, msg_id, msg)
    except Exception as e:
        logger.error(f"❌ Erreur update progress: {e}")

async def update_prediction_message(game_number: int, status: str, trouve: bool, rattrapage: int = 0):
    """Met à jour le message de prédiction avec le résultat final."""
    global attente_locked, pause_active, pause_counter, pause_cycle_index
    global pause_message_id, pause_end_time, pause_task

    if game_number not in pending_predictions:
        return

    pred = pending_predictions[game_number]
    suit = pred['suit']
    msg_id = pred['message_id']

    final_status = 'gagne' if trouve else 'perdu'

    # Mettre à jour les détails de la dernière prédiction + historique
    for exp in prediction_explanations:
        if exp.get('pred_game') == game_number and exp['status'] == 'en_cours':
            exp['status'] = final_status
            exp['result_game'] = game_number
            exp['rattrapage'] = rattrapage
            break
    if last_prediction_details and last_prediction_details.get('pred_game') == game_number:
        last_prediction_details['status'] = final_status
        last_prediction_details['result_game'] = game_number
        last_prediction_details['rattrapage'] = rattrapage

    new_msg = format_prediction_message(
        game_number, suit, final_status,
        rattrapage=rattrapage
    )

    # ── Section synchrone : supprimer avant tout await ────────────────────────
    del pending_predictions[game_number]

    pause_to_start = False
    pause_duration = None
    if not pause_active and pause_counter >= PREDICTIONS_BEFORE_PAUSE and not pending_predictions:
        pause_to_start = True
        pause_duration = PAUSE_CYCLE[pause_cycle_index % len(PAUSE_CYCLE)]
        pause_active = True
        pause_end_time = datetime.now() + timedelta(minutes=pause_duration)
        logger.info(f"⏸️ Pause verrouillée ({pause_duration} min) — aucun envoi possible")
    # ── Fin section synchrone ─────────────────────────────────────────────────

    if trouve:
        logger.info(f"✅ Gagné: #{game_number} {suit} (R{rattrapage})")
    else:
        logger.info(f"❌ Perdu: #{game_number} {suit}")
        if attente_mode:
            attente_locked = False
            logger.info("🔓 Mode Attente: PERDU détecté → prêt pour prochaine prédiction")

    status_key = 'gagne' if trouve else 'perdu'
    update_prediction_history_status(game_number, suit, status_key, game_number)

    # Enregistrer dans le bilan
    add_bilan_prediction(game_number, suit, rattrapage, status_key)

    try:
        prediction_entity = await resolve_channel(PREDICTION_CHANNEL_ID)
        if prediction_entity and msg_id:
            await client.edit_message(prediction_entity, msg_id, new_msg, parse_mode='markdown')
    except Exception as e:
        logger.error(f"❌ Erreur édition message #{game_number}: {e}")

    # Démarrer la pause si nécessaire
    if pause_to_start:
        try:
            prediction_entity = await resolve_channel(PREDICTION_CHANNEL_ID)
            if prediction_entity:
                pause_msg = format_pause_message(pause_duration, pause_duration * 60)
                sent = await client.send_message(prediction_entity, pause_msg)
                pause_message_id = sent.id
                pause_task = asyncio.create_task(pause_countdown_task(pause_duration))
                logger.info(f"⏸️ PAUSE DÉMARRÉE: {pause_duration} min (cycle index: {pause_cycle_index})")
        except Exception as e:
            logger.error(f"❌ Erreur envoi message pause: {e}")

# ============================================================================
# VÉRIFICATION DYNAMIQUE (dès que les cartes du joueur apparaissent)
# ============================================================================

async def check_prediction_result_dynamic(game_number: int, player_suits: List[str], is_finished: bool):
    """Vérification dynamique avec mise à jour de la progression (🔵/⬜).
    Rattrapages jusqu'à R3 (game, game+1, game+2, game+3).
    - Si le costume prédit est vu chez le joueur → GAGNÉ immédiatement (même si partie en cours)
    - Si la partie est finie sans le costume → passer au rattrapage suivant
    - Si la partie est en cours sans le costume → attendre (ne pas toucher aux numéros)
    Le numéro vérifié disparaît de la ligne de vérification seulement quand la vérification est concluante.
    """

    # Vérification directe (jeu prédit = jeu en cours)
    if game_number in pending_predictions:
        pred = pending_predictions[game_number]
        if pred.get('awaiting_rattrapage', 0) == 0:
            target_suit = pred['suit']

            if target_suit in player_suits:
                # Costume trouvé → GAGNÉ immédiatement (même si partie pas encore finie)
                if game_number not in pred['verified_games']:
                    pred['verified_games'].append(game_number)
                logger.info(f"🔍 [DYN] #{game_number}: {target_suit} ✅ trouvé (R0)")
                await update_prediction_message(game_number, 'gagne', True, 0)
            elif is_finished:
                # Partie terminée, costume absent → passer à R1
                if game_number not in pred['verified_games']:
                    pred['verified_games'].append(game_number)
                pred['awaiting_rattrapage'] = 1
                next_check = game_number + 1
                logger.info(f"🔍 [DYN] #{game_number}: {target_suit} ❌ absent (terminé) → R1 #{next_check}")
                await update_prediction_progress(game_number, next_check)
            else:
                # Partie encore en cours, costume pas encore visible → attendre
                logger.debug(f"🔍 [DYN] #{game_number}: partie en cours, attente du costume {target_suit}")
            return

    # Vérification rattrapages R1, R2, R3
    for original_game, pred in list(pending_predictions.items()):
        awaiting = pred.get('awaiting_rattrapage', 0)
        if awaiting <= 0:
            continue
        if game_number != original_game + awaiting:
            continue

        target_suit = pred['suit']

        if target_suit in player_suits:
            # Costume trouvé dans rattrapage → GAGNÉ immédiatement
            if game_number not in pred['verified_games']:
                pred['verified_games'].append(game_number)
            logger.info(f"🔍 [DYN] R{awaiting} #{game_number}: {target_suit} ✅ trouvé")
            await update_prediction_message(original_game, 'gagne', True, awaiting)
        elif is_finished:
            # Partie terminée, costume absent → rattrapage suivant ou PERDU
            if game_number not in pred['verified_games']:
                pred['verified_games'].append(game_number)
            if awaiting < 3:  # max R3
                pred['awaiting_rattrapage'] = awaiting + 1
                next_check = original_game + awaiting + 1
                logger.info(f"🔍 [DYN] R{awaiting} #{game_number}: {target_suit} ❌ (terminé) → R{awaiting+1} #{next_check}")
                await update_prediction_progress(original_game, next_check)
            else:
                logger.info(f"🔍 [DYN] R3 #{game_number}: {target_suit} ❌ → prédiction PERDUE")
                await update_prediction_message(original_game, 'perdu', False, 3)
        else:
            # Partie encore en cours → attendre
            logger.debug(f"🔍 [DYN] R{awaiting} #{game_number}: partie en cours - attente du costume {target_suit}")
        return

# ============================================================================
# COMPTEUR2 - Logique principale avec consultation Compteur5
# ============================================================================

async def process_compteur2(game_number: int, player_suits: List[str]):
    """
    Quand un costume atteint B absences consécutives, consulte Compteur5 :
    - Compteur5 dit 'manque'  → prédire le costume absent (suit lui-même)
    - Compteur5 dit 'inverse' → prédire le costume inverse (comportement normal)
    """
    global compteur2_absences, compteur2_last_game, compteur2_last_seen, compteur2_processed_games
    global last_prediction_details, prediction_explanations

    if not compteur2_active:
        return

    if game_number in compteur2_processed_games:
        return

    compteur2_processed_games.add(game_number)
    if len(compteur2_processed_games) > 200:
        oldest = min(compteur2_processed_games)
        compteur2_processed_games.discard(oldest)

    compteur2_last_game = game_number

    for suit in ALL_SUITS:
        last_seen = compteur2_last_seen.get(suit, 0)

        if suit in player_suits:
            if compteur2_absences[suit] > 0:
                logger.info(f"📊 Compteur2 {suit}: trouvé au jeu #{game_number} → reset (était {compteur2_absences[suit]})")
            compteur2_absences[suit] = 0
            compteur2_last_seen[suit] = game_number
        else:
            if last_seen == 0 or game_number == last_seen + 1:
                compteur2_absences[suit] += 1
            else:
                logger.info(
                    f"📊 Compteur2 {suit}: jeu #{game_number} non-consécutif "
                    f"(précédent #{last_seen}) → compteur remis à 1"
                )
                compteur2_absences[suit] = 1

            compteur2_last_seen[suit] = game_number
            count = compteur2_absences[suit]
            logger.info(f"📊 Compteur2 {suit}: absence joueur consécutive {count}/{compteur2_b} (jeu #{game_number})")

            if count >= compteur2_b:
                pred_game = game_number + 2

                if attente_mode and attente_locked:
                    logger.info(
                        f"🔒 Mode Attente verrouillé: B={compteur2_b} atteint pour {suit} "
                        f"→ prédiction ignorée (attend PERDU)"
                    )
                    compteur2_absences[suit] = 0
                    continue

                # ── Consultation Compteur5 ─────────────────────────────────
                if compteur5_active:
                    decision = compteur5_decision(suit)
                else:
                    decision = 'inverse'

                inv_suit = SUIT_INVERSE.get(suit, suit)
                c5_inv_count = compteur5_presences.get(inv_suit, 0)

                if decision == 'manque':
                    predict_suit = suit
                    logger.info(
                        f"🔮 Compteur5 → MANQUE: {suit} absent {compteur2_b}x "
                        f"mais {inv_suit} chaud {compteur5_bz}x "
                        f"→ prédit le manque {suit} pour #{pred_game}"
                    )
                else:
                    predict_suit = SUIT_INVERSE.get(suit, suit)
                    logger.info(
                        f"🔮 Compteur5 → INVERSE: {suit} absent {compteur2_b}x "
                        f"→ prédit l'inverse {predict_suit} pour #{pred_game}"
                    )

                # Sauvegarder les détails complets pour /explication
                detail = {
                    'game_triggered':   game_number,
                    'pred_game':        pred_game,
                    'absent_suit':      suit,
                    'c2_count':         count,
                    'c2_b':             compteur2_b,
                    'inv_suit':         inv_suit,
                    'c5_inv_count':     c5_inv_count,
                    'c5_bz':            compteur5_bz,
                    'c5_decision':      decision,
                    'predicted_suit':   predict_suit,
                    'predicted_at':     datetime.now(),
                    'status':           'en_cours',
                    'result_game':      None,
                }
                last_prediction_details = detail
                prediction_explanations.insert(0, detail)
                if len(prediction_explanations) > 20:
                    prediction_explanations.pop()

                await send_prediction(pred_game, predict_suit, suit, decision)
                compteur2_absences[suit] = 0

# ============================================================================
# BOUCLE DE POLLING API
# ============================================================================

async def api_polling_loop():
    global current_game_number, api_results_cache, player_processed_games

    loop = asyncio.get_event_loop()
    logger.info(f"🔄 Polling API démarré (intervalle: {API_POLL_INTERVAL}s)")

    while True:
        try:
            results = await loop.run_in_executor(None, get_latest_results)

            if results:
                for result in results:
                    game_number = result["game_number"]
                    is_finished = result["is_finished"]
                    player_cards = result.get("player_cards", [])

                    api_results_cache[game_number] = result

                    player_suits = player_suits_from_cards(player_cards)
                    ready = len(player_cards) >= 2

                    if not ready:
                        continue

                    current_game_number = game_number

                    p_display = " ".join(SUIT_DISPLAY.get(s, s) for s in player_suits) or "—"

                    # ── 1. VÉRIFICATION DYNAMIQUE ──────────────────────────────
                    await check_prediction_result_dynamic(game_number, player_suits, is_finished)

                    # ── 2. COMPTEUR5 + COMPTEUR2 (uniquement sur jeux terminés) ──────
                    if is_finished and game_number not in player_processed_games:
                        player_processed_games.add(game_number)
                        if len(player_processed_games) > 500:
                            oldest = min(player_processed_games)
                            player_processed_games.discard(oldest)

                        logger.info(
                            f"🃏 Jeu #{game_number} terminé | Joueur: {p_display} "
                            f"| Gagnant: {result.get('winner')}"
                        )

                        # Mettre à jour Compteur5 en premier
                        if compteur5_active:
                            update_compteur5(game_number, player_suits)

                        # Traiter Compteur2 (consulte Compteur5)
                        await process_compteur2(game_number, player_suits)

                        # Mettre à jour le bilan
                        update_bilan(game_number, player_suits)

                        # Détection fin de journée (jeu 1440)
                        if game_number >= END_OF_DAY_GAME:
                            today_key = datetime.now().strftime('%Y-%m-%d')
                            if today_key not in end_of_day_processed:
                                asyncio.create_task(process_end_of_day())

                if len(api_results_cache) > 300:
                    oldest = min(api_results_cache.keys())
                    del api_results_cache[oldest]

        except Exception as e:
            logger.error(f"❌ Erreur polling API: {e}")
            import traceback
            logger.error(traceback.format_exc())

        await asyncio.sleep(API_POLL_INTERVAL)

# ============================================================================
# RESET ET NETTOYAGE
# ============================================================================

async def cleanup_stale_predictions():
    global pending_predictions

    now = datetime.now()
    stale = []

    for game_number, pred in list(pending_predictions.items()):
        sent_time = pred.get('sent_time')
        if sent_time:
            age_minutes = (now - sent_time).total_seconds() / 60
            if age_minutes >= PREDICTION_TIMEOUT_MINUTES:
                stale.append(game_number)

    for game_number in stale:
        pred = pending_predictions.get(game_number)
        if pred:
            suit = pred.get('suit', '?')
            suit_display = SUIT_DISPLAY.get(suit, suit)
            age = int((now - pred['sent_time']).total_seconds() / 60)
            logger.warning(f"🧹 Prédiction #{game_number} ({suit}) supprimée — bloquée depuis {age} min")

            try:
                prediction_entity = await resolve_channel(PREDICTION_CHANNEL_ID)
                if prediction_entity and pred.get('message_id'):
                    expired_msg = (
                        f"💔 **PRÉDICTION #{game_number}**\n\n"
                        f"🎯 **Couleur:** {suit_display}\n"
                        f"⚠️ **Statut:** EXPIRÉE (timeout)"
                    )
                    await client.edit_message(prediction_entity, pred['message_id'], expired_msg, parse_mode='markdown')
            except Exception as e:
                logger.error(f"❌ Impossible d'éditer message expiré #{game_number}: {e}")

            del pending_predictions[game_number]

    if stale:
        logger.info(f"🧹 {len(stale)} prédiction(s) expirée(s) nettoyée(s)")

async def auto_reset_system():
    global pause_active, pause_end_time

    while True:
        try:
            await asyncio.sleep(60)

            now = datetime.now()

            # Vérifier pause bloquée
            if pause_active and pause_end_time:
                remaining = (pause_end_time - datetime.now()).total_seconds()
                if remaining <= -30:
                    logger.warning("🚨 Pause bloquée détectée, auto-correction...")
                    await end_pause()

            if pending_predictions:
                await cleanup_stale_predictions()

        except Exception as e:
            logger.error(f"❌ Erreur auto_reset: {e}")
            await asyncio.sleep(60)

async def perform_full_reset(reason: str):
    global pending_predictions, last_prediction_time, last_predicted_game_number
    global compteur2_absences, compteur2_last_game, attente_locked
    global compteur2_last_seen, compteur2_processed_games
    global player_processed_games, api_results_cache
    global compteur5_presences, compteur5_last_seen, compteur5_processed_games, compteur5_last_game
    global pause_active, pause_counter, pause_cycle_index, pause_message_id, pause_end_time, pause_task

    stats = len(pending_predictions)

    if pause_active:
        pause_active = False
        if pause_task and not pause_task.done():
            pause_task.cancel()
            try:
                await pause_task
            except asyncio.CancelledError:
                pass
        pause_message_id = None
        pause_end_time = None

    pending_predictions.clear()
    last_prediction_time = None

    compteur2_absences = {suit: 0 for suit in ALL_SUITS}
    compteur2_last_seen = {suit: 0 for suit in ALL_SUITS}
    compteur2_processed_games = set()
    compteur2_last_game = 0
    attente_locked = False

    compteur5_presences = {suit: 0 for suit in ALL_SUITS}
    compteur5_last_seen = {suit: 0 for suit in ALL_SUITS}
    compteur5_processed_games = set()
    compteur5_last_game = 0

    player_processed_games = set()
    api_results_cache = {}
    pause_counter = 0
    pause_cycle_index = 0
    last_predicted_game_number = 0

    reset_bilan()

    logger.info(f"🔄 {reason} - {stats} prédictions cleared")

    try:
        prediction_entity = await resolve_channel(PREDICTION_CHANNEL_ID)
        if prediction_entity and client and client.is_connected():
            await client.send_message(
                prediction_entity,
                f"🔄 **RESET SYSTÈME**\n\n{reason}\n\n"
                f"✅ Compteur2 & Compteur5 remis à zéro\n"
                f"✅ {stats} prédictions cleared\n\n"
                f"🤖 Baccarat AI"
            )
    except Exception as e:
        logger.error(f"❌ Notif reset failed: {e}")

# ============================================================================
# COMMANDES ADMIN
# ============================================================================

async def cmd_compteur2(event):
    global compteur2_active, compteur2_b, compteur2_absences, compteur2_last_game
    global compteur2_last_seen, compteur2_processed_games, player_processed_games

    if event.is_group or event.is_channel:
        return
    if event.sender_id != ADMIN_ID and ADMIN_ID != 0:
        await event.respond("🔒 Admin uniquement")
        return

    parts = event.message.message.strip().split()

    if len(parts) == 1 or (len(parts) == 2 and parts[1].lower() == 'status'):
        await event.respond(get_compteur2_status_text())
        return

    arg = parts[1].lower()

    if arg == 'on':
        compteur2_active = True
        compteur2_absences = {suit: 0 for suit in ALL_SUITS}
        compteur2_last_seen = {suit: 0 for suit in ALL_SUITS}
        compteur2_processed_games = set()
        player_processed_games = set()
        await event.respond(f"✅ Compteur2 ACTIVÉ | B={compteur2_b}\n\n" + get_compteur2_status_text())

    elif arg == 'off':
        compteur2_active = False
        await event.respond("❌ Compteur2 DÉSACTIVÉ")

    elif arg == 'reset':
        compteur2_absences = {suit: 0 for suit in ALL_SUITS}
        compteur2_last_seen = {suit: 0 for suit in ALL_SUITS}
        compteur2_processed_games = set()
        player_processed_games = set()
        compteur2_last_game = 0
        await event.respond("🔄 Compteur2 remis à zéro\n\n" + get_compteur2_status_text())

    elif arg == 'b':
        if len(parts) < 3:
            await event.respond("Usage: `/compteur2 b <valeur>` (ex: `/compteur2 b 4`)")
            return
        try:
            val = int(parts[2])
            if not 1 <= val <= 20:
                await event.respond("❌ B doit être entre 1 et 20")
                return
            old_b = compteur2_b
            compteur2_b = val
            compteur2_absences = {suit: 0 for suit in ALL_SUITS}
            compteur2_last_seen = {suit: 0 for suit in ALL_SUITS}
            compteur2_processed_games = set()
            player_processed_games = set()
            await event.respond(
                f"✅ Compteur2 B: {old_b} → {compteur2_b} | Compteurs remis à zéro\n\n"
                + get_compteur2_status_text()
            )
        except ValueError:
            await event.respond("❌ Valeur invalide. Usage: `/compteur2 b 4`")
    else:
        await event.respond(
            "📊 **COMPTEUR2 - Aide**\n\n"
            "`/compteur2` — Afficher l'état\n"
            "`/compteur2 on` — Activer\n"
            "`/compteur2 off` — Désactiver\n"
            "`/compteur2 b <val>` — Changer le seuil B\n"
            "`/compteur2 reset` — Remettre les compteurs à zéro"
        )

async def cmd_compteur5(event):
    global compteur5_active, compteur5_bz, compteur5_presences
    global compteur5_last_seen, compteur5_processed_games, compteur5_last_game

    if event.is_group or event.is_channel:
        return
    if event.sender_id != ADMIN_ID and ADMIN_ID != 0:
        await event.respond("🔒 Admin uniquement")
        return

    parts = event.message.message.strip().split()

    if len(parts) == 1 or (len(parts) == 2 and parts[1].lower() == 'status'):
        await event.respond(get_compteur5_status_text())
        return

    arg = parts[1].lower()

    if arg == 'on':
        compteur5_active = True
        compteur5_presences = {suit: 0 for suit in ALL_SUITS}
        compteur5_last_seen = {suit: 0 for suit in ALL_SUITS}
        compteur5_processed_games = set()
        compteur5_last_game = 0
        await event.respond(f"✅ Compteur5 ACTIVÉ | Bz={compteur5_bz}\n\n" + get_compteur5_status_text())

    elif arg == 'off':
        compteur5_active = False
        await event.respond(
            "❌ Compteur5 DÉSACTIVÉ\n\n"
            "⚠️ Le Compteur2 prédira l'inverse normalement."
        )

    elif arg == 'reset':
        compteur5_presences = {suit: 0 for suit in ALL_SUITS}
        compteur5_last_seen = {suit: 0 for suit in ALL_SUITS}
        compteur5_processed_games = set()
        compteur5_last_game = 0
        await event.respond("🔄 Compteur5 remis à zéro\n\n" + get_compteur5_status_text())

    elif arg == 'bz':
        if len(parts) < 3:
            await event.respond("Usage: `/compteur5 bz <valeur>` (ex: `/compteur5 bz 3`)")
            return
        try:
            val = int(parts[2])
            if not 1 <= val <= 30:
                await event.respond("❌ Bz doit être entre 1 et 30")
                return
            old_bz = compteur5_bz
            compteur5_bz = val
            compteur5_presences = {suit: 0 for suit in ALL_SUITS}
            compteur5_last_seen = {suit: 0 for suit in ALL_SUITS}
            compteur5_processed_games = set()
            compteur5_last_game = 0
            await event.respond(
                f"✅ Compteur5 Bz: {old_bz} → {compteur5_bz} | Compteurs remis à zéro\n\n"
                + get_compteur5_status_text()
            )
        except ValueError:
            await event.respond("❌ Valeur invalide. Usage: `/compteur5 bz 3`")

    else:
        await event.respond(
            "📈 **COMPTEUR5 - Aide**\n\n"
            "Compte les **présences consécutives** de chaque costume.\n"
            "Guide le Compteur2 :\n"
            "• Si INVERSE(S) présent ≥ Bz fois → **MANQUE** (prédit S)\n"
            "• Sinon → **INVERSE** (prédit INVERSE(S), normal)\n\n"
            "`/compteur5` — Afficher l'état\n"
            "`/compteur5 on` — Activer\n"
            "`/compteur5 off` — Désactiver\n"
            "`/compteur5 bz <val>` — Changer le seuil Bz\n"
            "`/compteur5 reset` — Remettre les compteurs à zéro"
        )

async def cmd_attente(event):
    global attente_mode, attente_locked

    if event.is_group or event.is_channel:
        return
    if event.sender_id != ADMIN_ID and ADMIN_ID != 0:
        await event.respond("🔒 Admin uniquement")
        return

    parts = event.message.message.strip().split()

    if len(parts) == 1 or (len(parts) == 2 and parts[1].lower() == 'status'):
        mode_str = "✅ ON" if attente_mode else "❌ OFF"
        lock_str = "🔒 Verrouillé (attend PERDU)" if (attente_mode and attente_locked) else "🔓 Prêt"
        await event.respond(
            f"🕐 **MODE ATTENTE**\n\n"
            f"Statut: {mode_str}\n"
            f"État: {lock_str}\n\n"
            f"`/attente on` — Activer\n"
            f"`/attente off` — Désactiver\n"
            f"`/attente reset` — Déverrouiller manuellement"
        )
        return

    arg = parts[1].lower()

    if arg == 'on':
        attente_mode = True
        attente_locked = False
        await event.respond("✅ **Mode Attente ACTIVÉ**\n\nÉtat actuel: 🔓 Prêt.")
    elif arg == 'off':
        attente_mode = False
        attente_locked = False
        await event.respond("❌ **Mode Attente DÉSACTIVÉ**")
    elif arg == 'reset':
        attente_locked = False
        status = "✅ ON" if attente_mode else "❌ OFF"
        await event.respond(f"🔓 **Mode Attente déverrouillé manuellement**\n\nMode Attente: {status}")
    else:
        await event.respond(
            "🕐 **MODE ATTENTE - Aide**\n\n"
            "`/attente on/off` — Activer/désactiver\n"
            "`/attente reset` — Déverrouiller manuellement"
        )

async def cmd_pause(event):
    global pause_active, pause_counter, pause_cycle_index, PAUSE_CYCLE, PREDICTIONS_BEFORE_PAUSE

    if event.is_group or event.is_channel:
        return
    if event.sender_id != ADMIN_ID and ADMIN_ID != 0:
        await event.respond("🔒 Admin uniquement")
        return

    try:
        parts = event.message.message.split()

        if len(parts) == 1:
            status_pause = "🟢 ACTIVE" if pause_active else "🔴 INACTIVE"
            time_info = ""
            if pause_active and pause_end_time:
                remaining = int((pause_end_time - datetime.now()).total_seconds())
                if remaining > 0:
                    mins = remaining // 60
                    secs = remaining % 60
                    time_info = f"\n⏳ Temps restant: {mins}:{secs:02d}"
                else:
                    time_info = "\n⏳ Temps écoulé (devrait se terminer...)"

            current_duration = PAUSE_CYCLE[pause_cycle_index % len(PAUSE_CYCLE)] if not pause_active else "En cours"

            await event.respond(
                f"⏸️ **SYSTÈME DE PAUSE**\n\n"
                f"Statut: {status_pause}{time_info}\n\n"
                f"📊 Configuration:\n"
                f"• Cycle: {PAUSE_CYCLE} minutes\n"
                f"• Prochaine pause: {current_duration} min\n"
                f"• Prédictions avant pause: {PREDICTIONS_BEFORE_PAUSE}\n"
                f"• Compteur actuel: {pause_counter}/{PREDICTIONS_BEFORE_PAUSE}\n"
                f"• Cycle actuel: #{pause_cycle_index + 1}\n\n"
                f"**Usage:**\n"
                f"`/pause on` - Activer manuellement\n"
                f"`/pause off` - Désactiver manuellement\n"
                f"`/pausecycle 3,5,4` - Modifier le cycle\n"
                f"`/pauseadd [texte]` - Ajouter expression reprise"
            )
            return

        arg = parts[1].lower()

        if arg == 'on':
            if pause_active:
                await event.respond("⏸️ Pause déjà active")
                return
            await start_pause()
            await event.respond("✅ **Pause activée manuellement**")
        elif arg == 'off':
            if not pause_active:
                await event.respond("▶️ Pas de pause active")
                return
            await end_pause()
            await event.respond("✅ **Pause désactivée manuellement**")
        else:
            await event.respond("❌ Usage: `/pause` ou `/pause on/off`")

    except Exception as e:
        logger.error(f"Erreur cmd_pause: {e}")
        await event.respond(f"❌ Erreur: {e}")

async def cmd_pausecycle(event):
    global PAUSE_CYCLE

    if event.is_group or event.is_channel:
        return
    if event.sender_id != ADMIN_ID and ADMIN_ID != 0:
        await event.respond("🔒 Admin uniquement")
        return

    try:
        parts = event.message.message.split()

        if len(parts) == 1:
            cycle_text = f"🔄 **CYCLE DE PAUSE**\n\nCycle actuel: **{PAUSE_CYCLE}** minutes\n\nOrdre des pauses:\n"
            for i, duration in enumerate(PAUSE_CYCLE, 1):
                cycle_text += f"{i}. Pause #{i}: {duration} minutes\n"
            cycle_text += f"\n**Usage:** `/pausecycle 3,5,4,6`"
            await event.respond(cycle_text)
            return

        arg = parts[1]
        try:
            new_cycle = [int(x.strip()) for x in arg.split(',')]
            if len(new_cycle) < 1:
                await event.respond("❌ Minimum 1 durée requise")
                return
            if any(d <= 0 or d > 60 for d in new_cycle):
                await event.respond("❌ Les durées doivent être entre 1 et 60 minutes")
                return
            old_cycle = PAUSE_CYCLE
            PAUSE_CYCLE = new_cycle
            await event.respond(
                f"✅ **Cycle modifié**\n\n"
                f"Ancien: {old_cycle}\n"
                f"Nouveau: **{PAUSE_CYCLE}**"
            )
            logger.info(f"Admin change cycle pause: {old_cycle} → {PAUSE_CYCLE}")
        except ValueError:
            await event.respond("❌ Format invalide. Usage: `/pausecycle 3,5,4`")

    except Exception as e:
        logger.error(f"Erreur cmd_pausecycle: {e}")
        await event.respond(f"❌ Erreur: {e}")

async def cmd_pauseadd(event):
    global RESUME_EXPRESSIONS

    if event.is_group or event.is_channel:
        return
    if event.sender_id != ADMIN_ID and ADMIN_ID != 0:
        await event.respond("🔒 Admin uniquement")
        return

    try:
        parts = event.message.message.split(' ', 1)

        if len(parts) < 2:
            examples = random.sample(RESUME_EXPRESSIONS, min(5, len(RESUME_EXPRESSIONS)))
            examples_text = "\n".join([f"• {ex[:60]}..." for ex in examples])
            await event.respond(
                f"📝 **EXPRESSIONS DE REPRISE**\n\n"
                f"Nombre actuel: **{len(RESUME_EXPRESSIONS)}** expressions\n\n"
                f"Exemples aléatoires:\n{examples_text}\n\n"
                f"**Commandes:**\n"
                f"`/pauseadd Votre expression` — Ajouter une expression\n"
                f"`/expressions` — Voir toutes les expressions numérotées\n"
                f"`/pauseremove <numéro>` — Supprimer une expression"
            )
            return

        new_expr = parts[1].strip()
        if len(new_expr) < 10:
            await event.respond("❌ Expression trop courte (min 10 caractères)")
            return
        if len(new_expr) > 300:
            await event.respond("❌ Expression trop longue (max 300 caractères)")
            return

        RESUME_EXPRESSIONS.append(new_expr)
        await event.respond(
            f"✅ **Expression ajoutée !**\n\n"
            f"📊 Total: **{len(RESUME_EXPRESSIONS)}** expressions\n"
            f"🆕 Nouvelle (#{len(RESUME_EXPRESSIONS)}): {new_expr[:80]}"
        )
        logger.info(f"Admin ajoute expression pause: {new_expr[:50]}...")

    except Exception as e:
        logger.error(f"Erreur cmd_pauseadd: {e}")
        await event.respond(f"❌ Erreur: {e}")

async def cmd_pauseremove(event):
    """Supprimer une expression de reprise par numéro."""
    global RESUME_EXPRESSIONS

    if event.is_group or event.is_channel:
        return
    if event.sender_id != ADMIN_ID and ADMIN_ID != 0:
        await event.respond("🔒 Admin uniquement")
        return

    try:
        parts = event.message.message.strip().split()

        if len(parts) < 2:
            await event.respond(
                "❌ **Usage:** `/pauseremove <numéro>`\n\n"
                "Exemple: `/pauseremove 3` pour supprimer l'expression numéro 3\n\n"
                "Utilisez `/expressions` pour voir la liste numérotée."
            )
            return

        try:
            num = int(parts[1])
        except ValueError:
            await event.respond("❌ Le numéro doit être un entier. Ex: `/pauseremove 5`")
            return

        if num < 1 or num > len(RESUME_EXPRESSIONS):
            await event.respond(
                f"❌ Numéro invalide. Choisissez entre 1 et {len(RESUME_EXPRESSIONS)}.\n"
                f"Utilisez `/expressions` pour voir la liste."
            )
            return

        removed = RESUME_EXPRESSIONS.pop(num - 1)
        await event.respond(
            f"🗑️ **Expression #{num} supprimée**\n\n"
            f"Supprimée: _{removed[:80]}_\n\n"
            f"📊 Reste: **{len(RESUME_EXPRESSIONS)}** expressions"
        )
        logger.info(f"Admin supprime expression #{num}: {removed[:50]}...")

    except Exception as e:
        logger.error(f"Erreur cmd_pauseremove: {e}")
        await event.respond(f"❌ Erreur: {e}")

async def cmd_expressions(event):
    """Afficher toutes les expressions de reprise numérotées."""
    global RESUME_EXPRESSIONS

    if event.is_group or event.is_channel:
        return
    if event.sender_id != ADMIN_ID and ADMIN_ID != 0:
        await event.respond("🔒 Admin uniquement")
        return

    try:
        parts = event.message.message.strip().split()
        page = 1
        per_page = 10

        if len(parts) >= 2:
            try:
                page = max(1, int(parts[1]))
            except ValueError:
                pass

        total = len(RESUME_EXPRESSIONS)
        total_pages = (total + per_page - 1) // per_page
        page = min(page, total_pages)

        start = (page - 1) * per_page
        end = min(start + per_page, total)

        lines = [
            f"📋 **EXPRESSIONS DE REPRISE** ({total} total)",
            f"Page {page}/{total_pages}",
            "═══════════════════════════════",
            ""
        ]

        for i in range(start, end):
            expr = RESUME_EXPRESSIONS[i]
            short = expr[:70] + ("..." if len(expr) > 70 else "")
            lines.append(f"**{i+1}.** {short}")
            lines.append("")

        lines.append("═══════════════════════════════")
        if total_pages > 1:
            lines.append(f"📄 `/expressions {page + 1}` pour la page suivante")
        lines.append(f"➕ `/pauseadd <texte>` — Ajouter")
        lines.append(f"🗑️ `/pauseremove <num>` — Supprimer")

        await event.respond("\n".join(lines))

    except Exception as e:
        logger.error(f"Erreur cmd_expressions: {e}")
        await event.respond(f"❌ Erreur: {e}")

async def cmd_history(event):
    if event.is_group or event.is_channel:
        return
    if event.sender_id != ADMIN_ID and ADMIN_ID != 0:
        await event.respond("🔒 Admin uniquement")
        return

    if not prediction_history:
        await event.respond("📜 Aucune prédiction dans l'historique.")
        return

    lines = [
        "📜 **HISTORIQUE DES PRÉDICTIONS**",
        "═══════════════════════════════════════",
        ""
    ]

    for i, pred in enumerate(prediction_history[:20], 1):
        pred_game = pred['predicted_game']
        suit = SUIT_DISPLAY.get(pred['suit'], pred['suit'])
        trig = SUIT_DISPLAY.get(pred['triggered_by'], pred['triggered_by'])
        time_str = pred['predicted_at'].strftime('%H:%M:%S')
        silent_tag = " [Attente]" if pred.get('silent') else ""
        mode = pred.get('compteur5_mode', 'inverse').upper()

        status = pred['status']
        if status == 'en_cours':
            status_str = "⏳ En cours..."
        elif status == 'gagne':
            status_str = "✅ GAGNÉ"
        elif status == 'perdu':
            status_str = "❌ PERDU"
        else:
            status_str = f"❓ {status}"

        lines.append(
            f"{i}. 🕐 `{time_str}` | **Game #{pred_game}** {suit}{silent_tag}\n"
            f"   📉 Déclenché par: {trig} absent {compteur2_b}x | C5: {mode}\n"
            f"   📊 Résultat: {status_str}"
        )
        lines.append("")

    if pending_predictions:
        lines.append("**🔮 PRÉDICTIONS ACTIVES:**")
        for num, pred in sorted(pending_predictions.items()):
            suit = SUIT_DISPLAY.get(pred['suit'], pred['suit'])
            ar = pred.get('awaiting_rattrapage', 0)
            mode = pred.get('compteur5_mode', 'inverse').upper()
            st = f"Attente R{ar} (#{num + ar})" if ar > 0 else "Vérification directe"
            lines.append(f"• Game #{num} {suit} [C5:{mode}]: {st}")
        lines.append("")

    lines.append("═══════════════════════════════════════")
    await event.respond("\n".join(lines))

async def cmd_channels(event):
    if event.is_group or event.is_channel:
        return
    if event.sender_id != ADMIN_ID and ADMIN_ID != 0:
        await event.respond("🔒 Admin uniquement")
        return

    pred_status = "❌"
    pred_name = "Inaccessible"

    try:
        if PREDICTION_CHANNEL_ID:
            pred_entity = await resolve_channel(PREDICTION_CHANNEL_ID)
            if pred_entity:
                pred_status = "✅"
                pred_name = getattr(pred_entity, 'title', 'Sans titre')
    except Exception as e:
        pred_status = f"❌ ({str(e)[:30]})"

    await event.respond(
        f"📡 **CONFIGURATION**\n\n"
        f"**Source des données:** API 1xBet (polling {API_POLL_INTERVAL}s)\n"
        f"**Jeux en cache:** {len(api_results_cache)}\n"
        f"**Jeux traités (joueur):** {len(player_processed_games)}\n\n"
        f"**Canal Prédiction:**\n"
        f"ID: `{PREDICTION_CHANNEL_ID}`\n"
        f"Status: {pred_status}\n"
        f"Nom: {pred_name}\n\n"
        f"**Paramètres:**\n"
        f"Compteur2 B={compteur2_b} | Actif: {'✅' if compteur2_active else '❌'}\n"
        f"Compteur5 Bz={compteur5_bz} | Actif: {'✅' if compteur5_active else '❌'}\n"
        f"Pause: {PREDICTIONS_BEFORE_PAUSE} pred | Cycle: {PAUSE_CYCLE}\n"
        f"Mode Attente: {'✅ ON' if attente_mode else '❌ OFF'}\n"
        f"Admin ID: `{ADMIN_ID}`"
    )

async def cmd_test(event):
    if event.is_group or event.is_channel:
        return
    if event.sender_id != ADMIN_ID and ADMIN_ID != 0:
        await event.respond("🔒 Admin uniquement")
        return

    await event.respond("🧪 Test de connexion au canal de prédiction...")

    try:
        if not PREDICTION_CHANNEL_ID:
            await event.respond("❌ PREDICTION_CHANNEL_ID non configuré")
            return

        prediction_entity = await resolve_channel(PREDICTION_CHANNEL_ID)
        if not prediction_entity:
            await event.respond(
                f"❌ **Canal inaccessible** `{PREDICTION_CHANNEL_ID}`\n\n"
                f"Vérifiez:\n"
                f"1. L'ID est correct\n"
                f"2. Le bot est administrateur du canal\n"
                f"3. Le bot a les permissions d'envoi"
            )
            return

        test_msg = format_prediction_message(
            9999, '♠', 'en_cours',
            current_check=9999, verified_games=[]
        ) + f"\n🕐 {datetime.now().strftime('%H:%M:%S')} [TEST]"

        sent = await client.send_message(prediction_entity, test_msg)
        await asyncio.sleep(2)

        win_msg = format_prediction_message(9999, '♠', 'gagne', rattrapage=0)
        await client.edit_message(prediction_entity, sent.id, win_msg, parse_mode='markdown')
        await asyncio.sleep(2)
        await client.delete_messages(prediction_entity, [sent.id])

        pred_name_display = getattr(prediction_entity, 'title', str(prediction_entity.id))
        await event.respond(
            f"✅ **TEST RÉUSSI!**\n\n"
            f"Canal: `{pred_name_display}`\n"
            f"Envoi, modification et suppression: OK"
        )

    except ChatWriteForbiddenError:
        await event.respond("❌ **Permission refusée** — Ajoutez le bot comme administrateur.")
    except Exception as e:
        await event.respond(f"❌ Échec du test: {e}")

async def cmd_reset(event):
    if event.is_group or event.is_channel:
        return
    if event.sender_id != ADMIN_ID and ADMIN_ID != 0:
        await event.respond("🔒 Admin uniquement")
        return

    await event.respond("🔄 Reset en cours...")
    await perform_full_reset("Reset manuel admin")
    await event.respond("✅ Reset effectué! Compteur2 & Compteur5 remis à zéro.")

async def cmd_status(event):
    if event.is_group or event.is_channel:
        return
    if event.sender_id != ADMIN_ID and ADMIN_ID != 0:
        await event.respond("🔒 Admin uniquement")
        return

    pause_info = "🟢 ACTIVE" if pause_active else "🔴 INACTIVE"
    if pause_active and pause_end_time:
        remaining = int((pause_end_time - datetime.now()).total_seconds())
        if remaining > 0:
            mins = remaining // 60
            secs = remaining % 60
            pause_info += f" (reste {mins}:{secs:02d})"

    lines = [
        "📈 **ÉTAT DU BOT**",
        "",
        get_compteur2_status_text(),
        "",
        get_compteur5_status_text(),
        "",
        f"⏸️ Pause: {pause_info} | Compteur: {pause_counter}/{PREDICTIONS_BEFORE_PAUSE}",
        f"🔮 Prédictions actives: {len(pending_predictions)}",
        f"📡 Source: API 1xBet (polling {API_POLL_INTERVAL}s)",
        f"📦 Jeux en cache: {len(api_results_cache)}",
    ]

    if pending_predictions:
        lines.append("")
        for num, pred in sorted(pending_predictions.items()):
            suit = SUIT_DISPLAY.get(pred['suit'], pred['suit'])
            trig = SUIT_DISPLAY.get(pred['triggered_by'], pred['triggered_by'])
            ar = pred.get('awaiting_rattrapage', 0)
            mode = pred.get('compteur5_mode', 'inverse').upper()
            st = f"R{ar} en attente (#{num+ar})" if ar > 0 else "Vérification directe"
            lines.append(f"• Game #{num} {suit} [C5:{mode}] (absent {trig}): {st}")

    await event.respond("\n".join(lines))

async def cmd_announce(event):
    if event.is_group or event.is_channel:
        return
    if event.sender_id != ADMIN_ID and ADMIN_ID != 0:
        await event.respond("🔒 Admin uniquement")
        return

    parts = event.message.message.split(' ', 1)
    if len(parts) < 2:
        await event.respond("Usage: `/announce Message`")
        return

    text = parts[1].strip()
    if len(text) > 500:
        await event.respond("❌ Trop long (max 500 caractères)")
        return

    try:
        prediction_entity = await resolve_channel(PREDICTION_CHANNEL_ID)
        if not prediction_entity:
            await event.respond("❌ Canal de prédiction non accessible")
            return

        now = datetime.now()
        msg = (
            f"╔══════════════════════════════════════╗\n"
            f"║     📢 ANNONCE OFFICIELLE 📢          ║\n"
            f"╠══════════════════════════════════════╣\n\n"
            f"{text}\n\n"
            f"╠══════════════════════════════════════╣\n"
            f"║  📅 {now.strftime('%d/%m/%Y')}  🕐 {now.strftime('%H:%M')}\n"
            f"╚══════════════════════════════════════╝\n\n"
            f"🤖 Baccarat AI"
        )
        sent = await client.send_message(prediction_entity, msg)
        await event.respond(f"✅ Annonce envoyée (ID: {sent.id})")
    except Exception as e:
        await event.respond(f"❌ Erreur: {e}")

async def send_autobilan_to_admin():
    """Envoie le bilan complet + conseils personnalisés en MP à l'admin."""
    global autobilan_last_sent

    if not ADMIN_ID:
        logger.warning("⚠️ ADMIN_ID non configuré, auto-bilan impossible")
        return

    from bilan import bilan_total_games, get_prediction_stats, get_gap_stats

    try:
        now = datetime.now()
        autobilan_last_sent = now

        intro = (
            f"👋 **Bonjour {ADMIN_NAME} !**\n\n"
            f"📊 Voici votre **rapport automatique** de {now.strftime('%Hh%M')} "
            f"du {now.strftime('%d/%m/%Y')} :\n\n"
            f"🤖 Baccarat AI analyse les données en temps réel et vous présente\n"
            f"un compte-rendu complet avec des recommandations personnalisées.\n"
        )

        try:
            await client.send_message(ADMIN_ID, intro)
        except Exception as e:
            logger.error(f"❌ Envoi intro auto-bilan: {e}")
            return

        messages = format_bilan_complet(compteur2_b, compteur5_bz)
        for msg in messages:
            if msg.strip():
                try:
                    await client.send_message(ADMIN_ID, msg)
                    await asyncio.sleep(0.5)
                except Exception as e:
                    logger.error(f"❌ Envoi partie bilan: {e}")

        pred_stats = get_prediction_stats()
        gap_stats = get_gap_stats()
        win_rate = pred_stats.get('win_rate', 0)
        total_preds = pred_stats.get('total', 0)
        rattrapage = pred_stats.get('rattrapage', {})

        risky_suit = max(ALL_SUITS, key=lambda s: gap_stats[s]['current'])
        risky_gap = gap_stats[risky_suit]['current']
        risky_name = SUIT_NAME_FR.get(risky_suit, risky_suit)
        risky_disp = SUIT_DISPLAY.get(risky_suit, risky_suit)

        all_avg_gaps = {s: gap_stats[s]['avg'] for s in ALL_SUITS}
        overall_avg = sum(all_avg_gaps.values()) / 4 if any(v > 0 for v in all_avg_gaps.values()) else 0
        suggested_b = max(2, min(8, round(overall_avg * 0.8))) if overall_avg > 0 else compteur2_b

        r0 = rattrapage.get(0, 0)
        r1 = rattrapage.get(1, 0)
        r2 = rattrapage.get(2, 0)
        r3 = rattrapage.get(3, 0)
        r_total = r0 + r1 + r2 + r3
        r0_pct = (r0 / r_total * 100) if r_total > 0 else 0
        r12_pct = ((r1 + r2) / r_total * 100) if r_total > 0 else 0

        actions_lines = []
        actions_lines.append("━━━━━━━━━━━━━━━━━━━━━━━━━━")
        actions_lines.append(f"🎯 **ACTIONS RECOMMANDÉES POUR {ADMIN_NAME.upper()}**")
        actions_lines.append("━━━━━━━━━━━━━━━━━━━━━━━━━━")
        actions_lines.append("")

        if total_preds >= 5:
            if win_rate >= 70 and r0_pct >= 50:
                actions_lines.append(
                    f"✅ **Votre configuration est OPTIMALE** — {win_rate:.0f}% de réussite "
                    f"dont {r0_pct:.0f}% de gains directs (R0).\n"
                    f"→ **Aucun changement nécessaire.** Maintenez **B={compteur2_b}** et **Bz={compteur5_bz}**."
                )
            elif win_rate < 50 and total_preds >= 10:
                if overall_avg > compteur2_b:
                    actions_lines.append(
                        f"⚠️ **Performance insuffisante** : {win_rate:.0f}% de réussite.\n"
                        f"L'écart moyen observé ({overall_avg:.1f}) dépasse votre seuil B={compteur2_b}.\n"
                        f"→ 💡 **Action recommandée** : Augmentez B\n"
                        f"   Commande : `/compteur2 b {suggested_b}`\n"
                        f"   (Permet de déclencher les prédictions plus tardivement, quand le signal est plus fort)"
                    )
                else:
                    new_b = max(2, compteur2_b - 1)
                    actions_lines.append(
                        f"⚠️ **Performance insuffisante** : {win_rate:.0f}% de réussite.\n"
                        f"→ 💡 **Action recommandée** : Essayez de diminuer B\n"
                        f"   Commande : `/compteur2 b {new_b}`\n"
                        f"   (Anticipe les prédictions un peu plus tôt)"
                    )
            elif r12_pct > 40:
                new_b = max(2, compteur2_b - 1)
                actions_lines.append(
                    f"📊 Vous avez beaucoup de rattrapages R1/R2 ({r12_pct:.0f}%).\n"
                    f"Le signal arrive un peu trop tard.\n"
                    f"→ 💡 **Action recommandée** : Anticipez légèrement\n"
                    f"   Commande : `/compteur2 b {new_b}`"
                )
            else:
                actions_lines.append(
                    f"📊 Performance correcte : {win_rate:.0f}% de réussite.\n"
                    f"→ Configuration **B={compteur2_b}** raisonnable. Continuez à surveiller."
                )

            actions_lines.append("")

            if overall_avg > 0:
                if compteur5_bz > overall_avg:
                    new_bz = max(1, compteur5_bz - 1)
                    actions_lines.append(
                        f"📈 **Bz={compteur5_bz}** est trop élevé pour vos données (écart moy: {overall_avg:.1f}).\n"
                        f"→ 💡 Réduisez Bz pour plus de sensibilité\n"
                        f"   Commande : `/compteur5 bz {new_bz}`"
                    )
                elif compteur5_bz < overall_avg * 0.5:
                    new_bz = min(5, compteur5_bz + 1)
                    actions_lines.append(
                        f"📈 **Bz={compteur5_bz}** est très bas — risque de faux signaux.\n"
                        f"→ 💡 Augmentez légèrement Bz\n"
                        f"   Commande : `/compteur5 bz {new_bz}`"
                    )
                else:
                    actions_lines.append(
                        f"📈 **Bz={compteur5_bz}** bien calibré (écart moy: {overall_avg:.1f}).\n"
                        f"→ Maintenez cette valeur."
                    )
        else:
            actions_lines.append(
                f"⏳ Pas encore assez de prédictions pour des recommandations précises.\n"
                f"({total_preds} prédiction(s) enregistrée(s) — minimum 5 requis)\n"
                f"→ Laissez tourner le bot et revenez consulter ce rapport dans quelques heures."
            )

        actions_lines.append("")

        suits_alert = []
        suits_watch = []
        for s in ALL_SUITS:
            curr = gap_stats[s]['current']
            max_e = gap_stats[s]['max_ever']
            if curr >= compteur2_b:
                pct = (curr / max_e * 100) if max_e > 0 else 0
                disp = SUIT_DISPLAY.get(s, s)
                name = SUIT_NAME_FR.get(s, s)
                if pct >= 80:
                    suits_alert.append(f"  🚨 {disp} {name} : absent {curr}/{max_e} jeux ({pct:.0f}% du max !)")
                else:
                    suits_watch.append(f"  ⚠️ {disp} {name} : absent {curr} jeux (seuil B={compteur2_b} atteint)")

        if suits_alert:
            actions_lines.append("🚨 **COSTUMES EN SITUATION CRITIQUE :**")
            actions_lines.extend(suits_alert)
            actions_lines.append("→ Vérifiez que le bot est bien actif et que les prédictions se déclenchent.")
            actions_lines.append("")
        if suits_watch:
            actions_lines.append("⚠️ **COSTUMES À SURVEILLER :**")
            actions_lines.extend(suits_watch)
            actions_lines.append("")

        if not suits_alert and not suits_watch:
            actions_lines.append("✅ Aucun costume en situation critique actuellement.")
            actions_lines.append("")

        try:
            await client.send_message(ADMIN_ID, "\n".join(actions_lines))
            await asyncio.sleep(0.3)
        except Exception as e:
            logger.error(f"❌ Envoi actions auto-bilan: {e}")

        if win_rate >= 70:
            perf_msg = f"🏆 Excellente performance ! {win_rate:.0f}% de réussite."
        elif win_rate >= 50:
            perf_msg = f"📊 Performance correcte : {win_rate:.0f}% de réussite. Continuez !"
        elif total_preds > 0:
            perf_msg = f"⚠️ Taux en dessous de 50% ({win_rate:.0f}%). Ajustez selon les recommandations ci-dessus."
        else:
            perf_msg = "🎯 Analyse en cours — pas encore assez de prédictions."

        alert = ""
        if risky_gap >= compteur2_b:
            alert = (
                f"\n\n🚨 **ALERTE** : {risky_disp} {risky_name} est absent depuis "
                f"**{risky_gap} jeux** — seuil B={compteur2_b} atteint !"
            )
        elif risky_gap >= compteur2_b - 1 and risky_gap > 0:
            alert = (
                f"\n\n⚠️ **ATTENTION** : {risky_disp} {risky_name} absent depuis "
                f"**{risky_gap} jeux** — approche du seuil B={compteur2_b}."
            )

        closing = (
            f"━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"📋 **SYNTHÈSE POUR {ADMIN_NAME.upper()}**\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━━━\n\n"
            f"{perf_msg}{alert}\n\n"
            f"⚙️ Config actuelle : **B={compteur2_b}** | **Bz={compteur5_bz}**\n"
            f"📊 Total jeux analysés : **{bilan_total_games}**\n"
            f"🎯 Total prédictions : **{total_preds}**\n"
            f"⏰ Prochain rapport automatique dans **{autobilan_interval_minutes} min**\n\n"
            f"💡 _Consultez `/conseils` pour une analyse approfondie à tout moment._\n"
            f"💪 _Votre bot BACCARAT AI veille 24h/24 pour vous, {ADMIN_NAME.split()[0]} !_\n\n"
            f"🤖 **Baccarat AI** — By Sossou Kouamé Appolinaire"
        )

        try:
            await client.send_message(ADMIN_ID, closing)
        except Exception as e:
            logger.error(f"❌ Envoi conclusion auto-bilan: {e}")

        logger.info(f"✅ Auto-bilan envoyé à l'admin #{ADMIN_ID} ({now.strftime('%H:%M')})")

    except Exception as e:
        logger.error(f"❌ Erreur auto-bilan: {e}")
        import traceback
        logger.error(traceback.format_exc())


async def process_end_of_day():
    """Traitement de fin de journée au jeu 1440 : message spécial, sauvegarde, reset."""
    global end_of_day_processed

    today_key = datetime.now().strftime('%Y-%m-%d')
    if today_key in end_of_day_processed:
        return
    end_of_day_processed.add(today_key)

    logger.info("🏁 Fin de journée détectée (jeu #1440) — traitement en cours...")

    if not ADMIN_ID:
        logger.warning("⚠️ ADMIN_ID non configuré, fin de journée non envoyée")
        return

    try:
        # 1. Générer et envoyer le message de fin de journée à l'admin
        messages = format_fin_de_journee_conseil(compteur2_b, compteur5_bz)
        for msg in messages:
            if msg.strip():
                try:
                    await client.send_message(ADMIN_ID, msg)
                    await asyncio.sleep(0.5)
                except Exception as e:
                    logger.error(f"❌ Envoi fin de journée: {e}")

        # 2. Sauvegarder les stats de la journée dans le fichier JSON
        saved = save_daily_summary(compteur2_b, compteur5_bz)
        if saved:
            logger.info("✅ Stats de la journée sauvegardées dans daily_stats.json")
            try:
                await client.send_message(
                    ADMIN_ID,
                    "💾 **Données sauvegardées** — Les stats de cette journée sont stockées "
                    "pour la comparaison de demain.\n\n"
                    "🔄 Remise à zéro de tous les compteurs dans 5 secondes..."
                )
            except Exception:
                pass
        else:
            logger.error("❌ Erreur sauvegarde stats quotidiennes")

        await asyncio.sleep(5)

        # 3. Remettre tout à zéro (compteurs + bilan)
        await perform_full_reset("Fin de journée — Jeu #1440 atteint")
        logger.info("✅ Reset fin de journée effectué")

        try:
            await client.send_message(
                ADMIN_ID,
                "✅ **Remise à zéro effectuée !**\n\n"
                "🚀 Le bot est prêt pour la nouvelle session (jeu #1).\n"
                f"📊 Consultez `/conseils` demain pour la comparaison J vs J-1.\n\n"
                "🤖 **Baccarat AI** — By Sossou Kouamé Appolinaire"
            )
        except Exception:
            pass

    except Exception as e:
        logger.error(f"❌ Erreur process_end_of_day: {e}")
        import traceback
        logger.error(traceback.format_exc())


async def autobilan_loop():
    """Boucle qui envoie le bilan automatiquement à l'intervalle défini."""
    global autobilan_interval_minutes

    logger.info(f"📊 Auto-bilan démarré (intervalle: {autobilan_interval_minutes} min)")

    while True:
        interval = autobilan_interval_minutes
        if interval <= 0:
            await asyncio.sleep(30)
            continue

        await asyncio.sleep(interval * 60)

        # Vérifier que l'intervalle n'a pas changé pendant le sleep
        if autobilan_interval_minutes <= 0:
            continue

        await send_autobilan_to_admin()


async def cmd_autobilan(event):
    """Configure et gère le bilan automatique."""
    global autobilan_interval_minutes, autobilan_task

    if event.is_group or event.is_channel:
        return
    if event.sender_id != ADMIN_ID and ADMIN_ID != 0:
        await event.respond("🔒 Admin uniquement")
        return

    try:
        parts = event.message.message.strip().split()

        # Afficher l'état actuel
        if len(parts) == 1:
            if autobilan_interval_minutes > 0:
                next_send = ""
                if autobilan_last_sent:
                    next_dt = autobilan_last_sent + timedelta(minutes=autobilan_interval_minutes)
                    remaining = int((next_dt - datetime.now()).total_seconds())
                    if remaining > 0:
                        m, s = divmod(remaining, 60)
                        next_send = f"\n⏳ Prochain rapport dans : {m}:{s:02d}"
                status = f"🟢 ACTIF — toutes les **{autobilan_interval_minutes} minutes**{next_send}"
            else:
                status = "🔴 DÉSACTIVÉ"

            await event.respond(
                f"📊 **BILAN AUTOMATIQUE**\n\n"
                f"Statut: {status}\n\n"
                f"**Usage:**\n"
                f"`/autobilan <minutes>` — Activer (ex: `/autobilan 1` à `/autobilan 5000`)\n"
                f"`/autobilan off` — Désactiver\n"
                f"`/autobilan now` — Envoyer maintenant\n\n"
                f"_Rapports envoyés en MP à l'admin_"
            )
            return

        arg = parts[1].lower()

        if arg == 'off':
            autobilan_interval_minutes = 0
            await event.respond(
                "🔴 **Bilan automatique désactivé**\n\n"
                "Utilisez `/autobilan <minutes>` pour réactiver."
            )
            logger.info("📊 Auto-bilan désactivé par admin")

        elif arg == 'now':
            await event.respond("⏳ Génération et envoi du bilan maintenant...")
            await send_autobilan_to_admin()
            await event.respond("✅ Bilan envoyé en MP !")

        else:
            try:
                minutes = int(arg)
                if minutes < 1:
                    await event.respond("❌ Minimum 1 minute entre chaque rapport.")
                    return
                if minutes > 5000:
                    await event.respond("❌ Maximum 5000 minutes.")
                    return

                was_disabled = (autobilan_interval_minutes == 0)
                autobilan_interval_minutes = minutes

                await event.respond(
                    f"✅ **Bilan automatique activé !**\n\n"
                    f"⏰ Intervalle: **{minutes} minutes**\n"
                    f"📬 Envoi en MP à l'admin (vous)\n"
                    f"👤 Rapport personnalisé pour {ADMIN_NAME}\n\n"
                    f"Commandes:\n"
                    f"`/autobilan now` — Envoyer immédiatement\n"
                    f"`/autobilan off` — Désactiver"
                )
                logger.info(f"📊 Auto-bilan configuré: {minutes} min")

            except ValueError:
                await event.respond(
                    "❌ Format invalide.\n\n"
                    "Usage: `/autobilan 30` (toutes les 30 minutes)\n"
                    "ou `/autobilan off` pour désactiver."
                )

    except Exception as e:
        logger.error(f"Erreur cmd_autobilan: {e}")
        await event.respond(f"❌ Erreur: {e}")


async def cmd_bilan(event):
    """Bilan complet : prédictions, manquements, fréquences, évolution, conseils."""
    if event.is_group or event.is_channel:
        return
    if event.sender_id != ADMIN_ID and ADMIN_ID != 0:
        await event.respond("🔒 Admin uniquement")
        return

    try:
        await event.respond("⏳ Génération du bilan en cours...")
        messages = format_bilan_complet(compteur2_b, compteur5_bz)
        for msg in messages:
            if msg.strip():
                await event.respond(msg)
    except Exception as e:
        logger.error(f"Erreur cmd_bilan: {e}")
        await event.respond(f"❌ Erreur bilan: {e}")

async def cmd_ecarts(event):
    """Rapport des écarts (manquements) par costume avec historique."""
    if event.is_group or event.is_channel:
        return
    if event.sender_id != ADMIN_ID and ADMIN_ID != 0:
        await event.respond("🔒 Admin uniquement")
        return

    try:
        rapport = format_ecarts(compteur2_b)
        await event.respond(rapport)
    except Exception as e:
        logger.error(f"Erreur cmd_ecarts: {e}")
        await event.respond(f"❌ Erreur: {e}")

async def cmd_conseils(event):
    """Conseils intelligents basés sur l'analyse des données."""
    if event.is_group or event.is_channel:
        return
    if event.sender_id != ADMIN_ID and ADMIN_ID != 0:
        await event.respond("🔒 Admin uniquement")
        return

    try:
        texte = generate_conseils(compteur2_b, compteur5_bz)
        await event.respond(
            f"💡 **CONSEILS INTELLIGENTS**\n"
            f"Configuration actuelle: B={compteur2_b} | Bz={compteur5_bz}\n\n"
            + texte
        )
    except Exception as e:
        logger.error(f"Erreur cmd_conseils: {e}")
        await event.respond(f"❌ Erreur: {e}")

async def cmd_explication(event):
    """Liste tableau des 20 dernières prédictions avec raisons (C2, C5, décision, résultat)."""
    if event.is_group or event.is_channel:
        return
    if event.sender_id != ADMIN_ID and ADMIN_ID != 0:
        await event.respond("🔒 Admin uniquement")
        return

    if not prediction_explanations:
        await event.respond(
            "❓ **Aucune prédiction enregistrée.**\n\n"
            "Aucune prédiction n'a encore été émise depuis le démarrage du bot.\n"
            "Attendez qu'un costume atteigne le seuil B."
        )
        return

    total = len(prediction_explanations)
    lines = [
        f"📋 **HISTORIQUE DES {total} DERNIÈRES PRÉDICTIONS**",
        f"⚙️ Paramètres actuels : B={compteur2_b} | Bz={compteur5_bz}",
        "━━━━━━━━━━━━━━━━━━━━━━━━━━",
    ]

    for i, d in enumerate(prediction_explanations, 1):
        absent_d = SUIT_DISPLAY.get(d['absent_suit'], d['absent_suit'])
        inv_d    = SUIT_DISPLAY.get(d['inv_suit'],    d['inv_suit'])
        pred_d   = SUIT_DISPLAY.get(d['predicted_suit'], d['predicted_suit'])
        pred_n   = SUIT_NAME_FR.get(d['predicted_suit'], d['predicted_suit'])

        # Heure
        heure = d['predicted_at'].strftime('%H:%M')

        # Raison C2
        c2_raison = f"{absent_d} absent {d['c2_count']}x"

        # Décision C5
        if d['c5_decision'] == 'inverse':
            c5_raison = f"C5:{inv_d}{d['c5_inv_count']}x≤1→INV"
        else:
            c5_raison = f"C5:{inv_d}{d['c5_inv_count']}x≥2→MNQ"

        # Résultat
        status = d.get('status', 'en_cours')
        if status == 'gagne':
            r = d.get('rattrapage', 0)
            res = f"✅R{r}"
        elif status == 'perdu':
            res = "❌"
        else:
            res = "⏳"

        lines.append(
            f"**{i:02d}.** #{d['pred_game']} | {heure} | {c2_raison} | {c5_raison} | → {pred_d}{pred_n} | {res}"
        )

    lines.append("━━━━━━━━━━━━━━━━━━━━━━━━━━")

    # Statistiques rapides
    gagne  = sum(1 for d in prediction_explanations if d.get('status') == 'gagne')
    perdu  = sum(1 for d in prediction_explanations if d.get('status') == 'perdu')
    en_cours = sum(1 for d in prediction_explanations if d.get('status') == 'en_cours')
    resolus = gagne + perdu
    wr = (gagne / resolus * 100) if resolus > 0 else 0

    inv_count = sum(1 for d in prediction_explanations if d.get('c5_decision') == 'inverse')
    mnq_count = sum(1 for d in prediction_explanations if d.get('c5_decision') == 'manque')

    lines.append(f"✅ Gagné: {gagne}  ❌ Perdu: {perdu}  ⏳ En cours: {en_cours}")
    lines.append(f"🏆 Taux de réussite : **{wr:.1f}%** ({resolus} résolues)")
    lines.append(f"🔵 Décisions C5 : INV={inv_count} | MNQ={mnq_count}")
    lines.append("")
    lines.append("_Légende: INV=Inverse | MNQ=Manque | R0=direct | R1/R2=rattrapage_")
    lines.append("🤖 **Baccarat AI** — By Sossou Kouamé Appolinaire")

    try:
        await event.respond("\n".join(lines))
    except Exception as e:
        logger.error(f"Erreur cmd_explication: {e}")
        await event.respond(f"❌ Erreur: {e}")


async def cmd_help(event):
    if event.is_group or event.is_channel:
        return

    await event.respond(
        "📖 **BACCARAT AI - AIDE**\n\n"
        "**🎮 Système de prédiction:**\n"
        "• Lit les cartes du joueur depuis l'API 1xBet\n"
        "• **Compteur2** compte les absences consécutives par costume\n"
        "• Quand un costume atteint B absences → consulte Compteur5\n\n"
        "**📈 Compteur5 :**\n"
        "• Compte les **présences** consécutives par costume\n"
        "• Si INVERSE(S) présent = 0 ou 1 → **INVERSE** (prédit INVERSE(S))\n"
        "• Si INVERSE(S) présent ≥ 2 → **MANQUE** (prédit S lui-même)\n"
        "• Prédiction à **+2** : jeu N détecte → prédit pour jeu N+2\n"
        "• Correspondances : ♠️↔♦️ | ❤️↔♣️\n\n"
        "**⏸️ Système de Pause:**\n"
        "• Pause automatique après chaque N prédictions\n"
        "• Compte à rebours en temps réel\n"
        "• Message de reprise aléatoire à la fin\n\n"
        "**🔧 Commandes Admin:**\n"
        "`/compteur2 [on/off/b <val>/reset]` — Compteur2\n"
        "`/compteur5 [on/off/bz <val>/reset]` — Compteur5\n"
        "`/attente [on/off/reset]` — Mode Attente\n"
        "`/pause [on/off]` — Système de pause\n"
        "`/pausecycle 3,5,4` — Modifier le cycle de pauses\n"
        "`/pauseadd <texte>` — Ajouter expression de reprise\n"
        "`/pauseremove <numéro>` — Supprimer une expression\n"
        "`/expressions [page]` — Voir toutes les expressions numérotées\n"
        "`/status` — État complet\n"
        "`/history` — Historique des prédictions\n"
        "`/channels` — Configuration\n"
        "`/test` — Tester le canal\n"
        "`/reset` — Reset complet\n"
        "`/announce <msg>` — Annonce\n\n"
        "**📊 Rapports & Analyses:**\n"
        "`/bilan` — Bilan complet (prédictions + écarts + fréquences + évolution + conseils)\n"
        "`/ecarts` — Rapport détaillé des manquements par costume\n"
        "`/conseils` — Recommandations intelligentes B/Bz\n"
        "`/explication` — Tableau des 20 dernières prédictions (raison C2, décision C5, résultat)\n\n"
        "`/help` — Cette aide"
    )

# ============================================================================
# CONFIGURATION DES HANDLERS
# ============================================================================

def setup_handlers():
    client.add_event_handler(cmd_compteur2, events.NewMessage(pattern=r'^/compteur2'))
    client.add_event_handler(cmd_compteur5, events.NewMessage(pattern=r'^/compteur5'))
    client.add_event_handler(cmd_attente, events.NewMessage(pattern=r'^/attente'))
    client.add_event_handler(cmd_pause, events.NewMessage(pattern=r'^/pause(?!\w)'))
    client.add_event_handler(cmd_pausecycle, events.NewMessage(pattern=r'^/pausecycle'))
    client.add_event_handler(cmd_pauseadd, events.NewMessage(pattern=r'^/pauseadd'))
    client.add_event_handler(cmd_pauseremove, events.NewMessage(pattern=r'^/pauseremove'))
    client.add_event_handler(cmd_expressions, events.NewMessage(pattern=r'^/expressions'))
    client.add_event_handler(cmd_autobilan, events.NewMessage(pattern=r'^/autobilan'))
    client.add_event_handler(cmd_bilan, events.NewMessage(pattern=r'^/bilan$'))
    client.add_event_handler(cmd_ecarts, events.NewMessage(pattern=r'^/ecarts$'))
    client.add_event_handler(cmd_conseils, events.NewMessage(pattern=r'^/conseils$'))
    client.add_event_handler(cmd_explication, events.NewMessage(pattern=r'^/explication$'))
    client.add_event_handler(cmd_status, events.NewMessage(pattern=r'^/status$'))
    client.add_event_handler(cmd_history, events.NewMessage(pattern=r'^/history$'))
    client.add_event_handler(cmd_help, events.NewMessage(pattern=r'^/help$'))
    client.add_event_handler(cmd_reset, events.NewMessage(pattern=r'^/reset$'))
    client.add_event_handler(cmd_channels, events.NewMessage(pattern=r'^/channels$'))
    client.add_event_handler(cmd_test, events.NewMessage(pattern=r'^/test$'))
    client.add_event_handler(cmd_announce, events.NewMessage(pattern=r'^/announce'))

# ============================================================================
# DÉMARRAGE
# ============================================================================

async def start_bot():
    global client, prediction_channel_ok

    session = os.getenv('TELEGRAM_SESSION', '')
    client = TelegramClient(StringSession(session), API_ID, API_HASH)

    try:
        await client.start(bot_token=BOT_TOKEN)
        setup_handlers()

        if PREDICTION_CHANNEL_ID:
            try:
                pred_entity = await resolve_channel(PREDICTION_CHANNEL_ID)
                if pred_entity:
                    prediction_channel_ok = True
                    logger.info(f"✅ Canal prédiction OK: {getattr(pred_entity, 'title', 'Unknown')}")
                else:
                    logger.error(f"❌ Canal prédiction inaccessible: {PREDICTION_CHANNEL_ID}")
            except Exception as e:
                logger.error(f"❌ Erreur vérification canal: {e}")

        # Charger l'historique quotidien J-1 au démarrage
        yest = load_yesterday_summary()
        if yest:
            logger.info(f"📅 Historique J-1 chargé : {yest.get('date','?')} ({yest.get('total_preds',0)} prédictions, {yest.get('win_rate',0):.1f}% réussite)")
        else:
            logger.info("📅 Aucun historique J-1 disponible (première session)")

        logger.info(
            f"🤖 Bot démarré | Compteur2 B={compteur2_b} | Compteur5 Bz={compteur5_bz} "
            f"| Pause: {PREDICTIONS_BEFORE_PAUSE} pred/cycle {PAUSE_CYCLE}"
        )
        return True

    except Exception as e:
        logger.error(f"❌ Erreur démarrage: {e}")
        return False

async def main():
    try:
        if not await start_bot():
            return

        asyncio.create_task(auto_reset_system())
        asyncio.create_task(api_polling_loop())
        asyncio.create_task(autobilan_loop())
        logger.info("🔄 Auto-reset, polling API et auto-bilan démarrés")

        app = web.Application()
        app.router.add_get('/health', lambda r: web.Response(text="OK"))
        app.router.add_get('/', lambda r: web.Response(text="BACCARAT AI 🤖 Running"))

        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, '0.0.0.0', PORT)
        await site.start()

        logger.info(f"🌐 Serveur web démarré sur port {PORT}")

        await client.run_until_disconnected()

    except Exception as e:
        logger.error(f"❌ Erreur main: {e}")
    finally:
        if client and client.is_connected():
            await client.disconnect()
            logger.info("🔌 Déconnecté")

if __name__ == '__main__':
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Arrêté par l'utilisateur")
    except Exception as e:
        logger.error(f"Fatal: {e}")
        sys.exit(1)
