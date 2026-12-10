"""
fifa25-bot - Upload Parser
Reconhece os formatos de JSON retornados pela API do ESportsBattle
(football.esportsbattle.com) e devolve sempre uma lista de partidas no
formato "achatado" que app.save_match() já sabe gravar.

Formatos reconhecidos:
  1. "nearest-matches": lista de partidas já no formato achatado
     (cada item já tem participant1/participant2/score1/score2/location/...)
  2. "locations/streaming": lista de estádios (id, token, matchCount, tournaments)
     -> não tem partidas; é só um índice. Ignorado com aviso.
  3. "locations/{id}/streaming": lista de torneios, cada um com "matches": [...]
     -> extrai e achata match['tournament'] a partir do torneio pai quando faltar
  4. "tournaments/{id}/results": objeto único com "results": [...] (classificação)
     -> não tem partidas individuais com placar por jogo; vira só atualização
        de estatísticas de jogador (nome, time), não de partida. Ignorado com aviso
        quando não há "matches" no mesmo objeto.

Qualquer outro formato não reconhecido é rejeitado com uma mensagem clara.
"""

import logging
from typing import Any, Dict, List, Tuple

logger = logging.getLogger(__name__)


class UnrecognizedFormatError(ValueError):
    """JSON não corresponde a nenhum formato conhecido da API."""


def _is_flat_match(item: Any) -> bool:
    """Um item de 'nearest-matches': já tem participant1/participant2."""
    return (
        isinstance(item, dict)
        and 'id' in item
        and ('participant1' in item or 'participant2' in item)
    )


def _is_location_index(item: Any) -> bool:
    """Um item do índice de estádios: tem matchCount e NÃO tem 'matches'."""
    return (
        isinstance(item, dict)
        and 'matchCount' in item
        and 'matches' not in item
    )


def _is_tournament_with_matches(item: Any) -> bool:
    """Um torneio de 'locations/{id}/streaming': tem 'matches': [...]."""
    return isinstance(item, dict) and isinstance(item.get('matches'), list)


def _flatten_tournament_matches(tournament: Dict) -> List[Dict]:
    """Extrai match_data de um torneio, preenchendo 'tournament' quando faltar."""
    matches = tournament.get('matches', [])
    tournament_summary = {
        'id': tournament.get('id'),
        'status_id': tournament.get('status_id'),
        'token': tournament.get('token'),
        'token_international': tournament.get('token_international'),
    }
    flattened = []
    for m in matches:
        if not isinstance(m, dict):
            continue
        if not m.get('tournament'):
            m = {**m, 'tournament': tournament_summary}
        flattened.append(m)
    return flattened


def parse_upload(data: Any) -> Tuple[List[Dict], str]:
    """
    Recebe o JSON já decodificado (list ou dict) e devolve:
      (lista_de_match_data_achatados, descricao_do_formato_detectado)

    Lança UnrecognizedFormatError se não reconhecer o formato.
    """
    # --- Caso 1: lista de partidas já achatadas (nearest-matches) ---
    if isinstance(data, list) and data and all(
        _is_flat_match(x) or _is_tournament_with_matches(x) or _is_location_index(x)
        for x in data
    ):
        if all(_is_flat_match(x) for x in data):
            return data, "nearest-matches (partidas já no formato de partida)"

        if all(_is_tournament_with_matches(x) for x in data):
            flattened: List[Dict] = []
            for tournament in data:
                flattened.extend(_flatten_tournament_matches(tournament))
            return flattened, "locations/{id}/streaming (torneios com partidas)"

        if all(_is_location_index(x) for x in data):
            raise UnrecognizedFormatError(
                "Este arquivo é o índice de estádios (locations/streaming) — "
                "ele não contém partidas, só a lista de estádios e quantas "
                "partidas cada um tem agora. Abra "
                "/api/locations/{id}/streaming para cada estádio com "
                "matchCount > 0 e envie esse arquivo."
            )

        # lista mista (não deveria acontecer, mas não travar o upload por isso)
        flattened = []
        for x in data:
            if _is_flat_match(x):
                flattened.append(x)
            elif _is_tournament_with_matches(x):
                flattened.extend(_flatten_tournament_matches(x))
        if flattened:
            return flattened, "lista mista de partidas e torneios"
        raise UnrecognizedFormatError(
            "A lista enviada não contém partidas reconhecíveis."
        )

    # --- Caso 2: objeto único de resultado de torneio (classificação) ---
    if isinstance(data, dict) and 'results' in data:
        if isinstance(data.get('matches'), list):
            # alguns retornos de resultado também trazem 'matches'
            flattened = _flatten_tournament_matches(data)
            if flattened:
                return flattened, "tournaments/{id}/results (com partidas)"
        raise UnrecognizedFormatError(
            "Este arquivo é a classificação de um torneio "
            "(tournaments/{id}/results) — ele tem vitórias/derrotas/gols "
            "totais por jogador, mas não o placar de cada partida "
            "individual, então não há o que gravar em 'partidas'. Use o "
            "arquivo de locations/{id}/streaming para os placares."
        )

    # --- Caso 3: um único torneio solto (não dentro de lista) ---
    if _is_tournament_with_matches(data):
        return (
            _flatten_tournament_matches(data),
            "torneio único com partidas",
        )

    # --- Caso 4: uma única partida solta ---
    if _is_flat_match(data):
        return [data], "partida única"

    raise UnrecognizedFormatError(
        "Formato de JSON não reconhecido. Eram esperados: a lista de "
        "'nearest-matches', a lista de torneios de "
        "'locations/{id}/streaming', ou um objeto de "
        "'tournaments/{id}/results'."
    )
