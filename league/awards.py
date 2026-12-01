from datetime import timedelta
from statistics import pstdev

from django.db.models import Max

from .badges import MIN_GAMES
from .models import Match, Player

MIN_STREAK = 3
MIN_MARGIN = 4
WEEK_DAYS = 7
WEEK_MIN_GAMES = 2
MIN_PAIR_GAMES = 3
MIN_NARROW = 2


def _holders(scores, best):
    """Giocatori a pari merito sul valore migliore (best = max o min); scores = {player: valore}."""
    if not scores:
        return [], None
    top = best(round(v, 6) for v in scores.values())
    return [p for p, v in scores.items() if round(v, 6) == top], top


def awards():
    """Premi che cambiano di mano a ogni partita: [{icon, title, desc, holders, detail}]."""
    players = {p.id: p for p in Player.objects.all()}
    st = {pid: {'games': 0, 'gf': 0, 'ga': 0, 'gds': [], 'res': [], 'narrow': 0, 'wk': [0, 0, 0]} for pid in players}  # wk: partite, punti, gol di scarto
    last_played = Match.objects.filter(played=True).aggregate(Max('scheduled_at'))['scheduled_at__max']
    since = last_played - timedelta(days=WEEK_DAYS) if last_played else None
    pairs = {}  # (id, id) -> [partite, punti, gol di scarto], solo 2v2
    biggest = None  # (scarto, gol vincitore, gol perdente, vincitori, sconfitti)
    matches = (Match.objects.filter(played=True).order_by('scheduled_at', 'id')
               .prefetch_related('team1', 'team2'))
    for m in matches:
        for team, gf, ga in ((m.team1.all(), m.score1, m.score2), (m.team2.all(), m.score2, m.score1)):
            for p in team:
                s = st[p.id]
                s['games'] += 1
                s['gf'] += gf
                s['ga'] += ga
                s['gds'].append(gf - ga)
                s['res'].append('w' if gf > ga else ('l' if gf < ga else 'd'))
                s['narrow'] += gf - ga == 1
                if m.scheduled_at >= since:
                    s['wk'][0] += 1
                    s['wk'][1] += m.points_per_winner if gf > ga else (1 if gf == ga else 0)
                    s['wk'][2] += gf - ga
        if m.mode == Match.TWO_V_TWO:
            for team, gf, ga in ((m.team1.all(), m.score1, m.score2), (m.team2.all(), m.score2, m.score1)):
                pr = pairs.setdefault(tuple(sorted(p.id for p in team)), [0, 0, 0])
                pr[0] += 1
                pr[1] += m.points_per_winner if gf > ga else (1 if gf == ga else 0)
                pr[2] += gf - ga
        margin = abs(m.score1 - m.score2)
        if margin >= MIN_MARGIN and (biggest is None or margin >= biggest[0]):  # a parità vince il più recente
            win1 = m.score1 > m.score2
            biggest = (margin, max(m.score1, m.score2), min(m.score1, m.score2),
                       list(m.team1.all() if win1 else m.team2.all()), list(m.team2.all() if win1 else m.team1.all()))

    out = []
    regulars = {players[pid]: s for pid, s in st.items() if s['games'] >= MIN_GAMES}

    week = {players[pid]: s['wk'] for pid, s in st.items() if s['wk'][0] >= WEEK_MIN_GAMES}
    if week:
        # % di punti conquistati nei 7 giorni, a parità scarto reti a partita
        score = {p: (round(pts / (3 * n), 6), round(gd / n, 6)) for p, (n, pts, gd) in week.items()}
        top = max(score.values())
        holders = [p for p, v in score.items() if v == top]
        n, pts, gd = week[holders[0]]
        out.append({'icon': '🏅', 'title': 'Giocatore della settimana', 'holders': holders,
                    'desc': f'Il migliore dei {WEEK_DAYS} giorni fino all\'ultima partita (min. {WEEK_MIN_GAMES} partite)',
                    'detail': f'{round(100 * pts / (3 * n))}% di punti, scarto reti {gd:+d} in {n} partite'})

    duos = {ids: (round(pts / (3 * n), 6), round(gd / n, 6), n)
            for ids, (n, pts, gd) in pairs.items() if n >= MIN_PAIR_GAMES}
    if duos:
        top = max(duos.values())
        best = [ids for ids, v in duos.items() if v == top]
        n, pts, gd = pairs[best[0]]
        out.append({'icon': '🤝', 'title': "Coppia d'oro", 'holders': [players[i] for ids in best for i in ids],
                    'desc': f'La coppia 2v2 con più punti (min. {MIN_PAIR_GAMES} partite insieme)',
                    'detail': f'{round(100 * pts / (3 * n))}% di punti in {n} partite'})

    holders, v = _holders({players[pid]: s['narrow'] for pid, s in st.items() if s['narrow'] >= MIN_NARROW}, max)
    if holders:
        out.append({'icon': '🧊', 'title': 'Il Cinico', 'holders': holders,
                    'desc': 'Più vittorie di misura, per un solo gol', 'detail': f'{int(v)} vittorie per 1 gol'})

    if biggest:
        margin, hi, lo, winners, losers = biggest
        out.append({'icon': '😱', 'title': 'Cappotto', 'holders': winners, 'desc': 'La più grande imbarcata della lega',
                    'detail': f'{hi}-{lo} contro ' + ' + '.join(p.name for p in losers)})

    holders, v = _holders({p: s['ga'] / s['games'] for p, s in regulars.items()}, min)
    if holders:
        out.append({'icon': '🧱', 'title': 'Il Muro', 'holders': holders,
                    'desc': 'Meno gol subiti a partita', 'detail': f'{v:.2f} subiti a partita'})
    holders, v = _holders({p: s['gf'] / s['games'] for p, s in regulars.items()}, max)
    if holders:
        out.append({'icon': '💣', 'title': 'Il Cannoniere', 'holders': holders,
                    'desc': 'Più gol fatti a partita', 'detail': f'{v:.2f} fatti a partita'})
    holders, v = _holders({p: pstdev(s['gds']) for p, s in regulars.items()}, max)
    if holders and v > 0:
        out.append({'icon': '🎢', 'title': 'Montagne russe', 'holders': holders,
                    'desc': 'Il più imprevedibile: risultati ora enormi, ora disastrosi',
                    'detail': f'scarto reti ±{v:.1f}'})

    def run(res):
        n = 0
        for r in reversed(res):
            if r != res[-1]:
                break
            n += 1
        return n

    for kind, icon, title, desc, unit in (
            ('w', '🚀', 'In fiamma', 'Serie aperta di vittorie', 'vittorie di fila'),
            ('l', '🪦', 'In caduta libera', 'Serie aperta di sconfitte', 'sconfitte di fila')):
        runs = {players[pid]: run(s['res']) for pid, s in st.items() if s['res'] and s['res'][-1] == kind}
        holders, v = _holders({p: n for p, n in runs.items() if n >= MIN_STREAK}, max)
        if holders:
            out.append({'icon': icon, 'title': title, 'holders': holders, 'desc': desc, 'detail': f'{int(v)} {unit}'})
    return out


def _longest(res, kind):
    best = cur = 0
    for r in res:
        cur = cur + 1 if r == kind else 0
        best = max(best, cur)
    return best


def player_table():
    """Una riga per giocatore con almeno una partita: medie gol, serie in corso e record di serie.

    best_gf / best_ga marcano i titolari di Cannoniere / Muro (solo chi ha MIN_GAMES partite),
    best_narrow quello del Cinico (vittorie di misura, almeno MIN_NARROW), best_week quello del
    Giocatore della settimana (wk_n partite, wk_pct % di punti e wk_gd scarto reti negli ultimi WEEK_DAYS giorni)."""
    players = {p.id: p for p in Player.objects.all()}
    st = {pid: {'gf': 0, 'ga': 0, 'narrow': 0, 'res': [], 'wk': [0, 0, 0]} for pid in players}
    last_played = Match.objects.filter(played=True).aggregate(Max('scheduled_at'))['scheduled_at__max']
    since = last_played - timedelta(days=WEEK_DAYS) if last_played else None
    matches = (Match.objects.filter(played=True).order_by('scheduled_at', 'id')
               .prefetch_related('team1', 'team2'))
    for m in matches:
        for team, gf, ga in ((m.team1.all(), m.score1, m.score2), (m.team2.all(), m.score2, m.score1)):
            for p in team:
                s = st[p.id]
                s['gf'] += gf
                s['ga'] += ga
                s['narrow'] += gf - ga == 1
                s['res'].append('w' if gf > ga else ('l' if gf < ga else 'd'))
                if m.scheduled_at >= since:
                    s['wk'][0] += 1
                    s['wk'][1] += m.points_per_winner if gf > ga else (1 if gf == ga else 0)
                    s['wk'][2] += gf - ga

    rows = []
    for pid, s in st.items():
        n = len(s['res'])
        if not n:
            continue
        last, streak = s['res'][-1], 0
        for r in reversed(s['res']):
            if r != last:
                break
            streak += 1
        rows.append({'player': players[pid], 'games': n, 'gf_pm': s['gf'] / n, 'ga_pm': s['ga'] / n, 'narrow': s['narrow'],
                     'streak_kind': last if last != 'd' else None, 'streak': streak if last != 'd' else 0,
                     'best_win': _longest(s['res'], 'w'), 'best_loss': _longest(s['res'], 'l'),
                     'wk_n': s['wk'][0], 'wk_gd': s['wk'][2],
                     'wk_pct': round(100 * s['wk'][1] / (3 * s['wk'][0])) if s['wk'][0] else None,
                     'wk_score': (round(s['wk'][1] / (3 * s['wk'][0]), 6), round(s['wk'][2] / s['wk'][0], 6))
                     if s['wk'][0] >= WEEK_MIN_GAMES else None})
    regulars = [r for r in rows if r['games'] >= MIN_GAMES]
    if regulars:
        top_gf = max(round(r['gf_pm'], 6) for r in regulars)
        top_ga = min(round(r['ga_pm'], 6) for r in regulars)
        for r in regulars:
            r['best_gf'] = round(r['gf_pm'], 6) == top_gf
            r['best_ga'] = round(r['ga_pm'], 6) == top_ga
    cynics = [r['narrow'] for r in rows if r['narrow'] >= MIN_NARROW]
    for r in rows:
        r['best_narrow'] = bool(cynics) and r['narrow'] == max(cynics)
    week = [r['wk_score'] for r in rows if r['wk_score']]
    for r in rows:
        r['best_week'] = bool(week) and r['wk_score'] == max(week)
    rows.sort(key=lambda r: (-r['games'], r['player'].name.lower()))
    return rows
