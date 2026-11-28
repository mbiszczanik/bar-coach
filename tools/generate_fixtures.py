"""Generate invented integration scenarios. No replay input is accepted."""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path

from barcoach.milestones import BOMBERS, DEFENSE_TOWERS, MILESTONE_DEFS


def scenario_id(label: str) -> str:
    return hashlib.sha256(('invented-barcoach-v1:' + label).encode()).hexdigest()[:32]


SHORT_MATCH, FULL_MATCH, GEO_MATCH = (scenario_id(n) for n in ('short', 'full', 'geo'))
PROCESSED_8V8, UNPROCESSED_8V8, NON_8V8 = (scenario_id(n) for n in ('processed', 'pending', 'small'))


def definitions() -> list[dict]:
    names = sorted(set().union(*MILESTONE_DEFS.values(), BOMBERS, DEFENSE_TOWERS,
                              {'armcom', 'armmex', 'armwin', 'armlab', 'armalab', 'armack', 'armtank'}))
    return [dict(definitionID=i, definitionName=n, name='Test ' + n, metalCost=100,
                 weaponCount=int(n in BOMBERS or n in DEFENSE_TOWERS or n == 'armtank'),
                 isCommander=n == 'armcom', isMetalExtractor=n in {'armmex', 'armmoho'},
                 isFactory=n in {'armlab', 'armalab', 'armap', 'corap'},
                 unitGroup='buildert2' if n in {'armalab', 'armack'} else '')
            for i, n in enumerate(names, 1)]


def match_payload(gid: str, day: int, frames: int, *, me: int = 3, history: bool = False) -> dict:
    spots = ['Front', 'Second front', 'Geo', 'Front', 'Geo sea', 'Geo', 'Air', 'Beach sea',
             'Pond', 'Second front', 'Tech', 'Pond', 'Tech', 'Geo sea', 'Air', 'Beach sea']
    if gid == GEO_MATCH:
        spots = ['Front', 'Front', 'Second front', 'Pond', 'Tech', 'Geo', 'Air', 'Beach sea',
                 'Front', 'Second front', 'Geo sea', 'Pond', 'Geo', 'Tech', 'Air', 'Beach sea']
    players = []
    for t in range(16):
        uid = (1017 if history else 1001) if t == me else 2000 + day * 16 + t
        name = 'Player01' if t == me else f'Player{t + 100:03d}'
        if gid == FULL_MATCH:
            name = {0: 'Player33', 9: 'Player36', 15: 'Player42'}.get(t, name)
            spots[me] = 'Front'
        if gid == GEO_MATCH and t == 5:
            uid, name = 1058, 'Player58'
        players.append(dict(gameID=gid, teamID=t, userID=uid, name=name, allyTeamID=t % 2,
                            skill=20.0 if t == me else 35.0 + t, skillUncertainty=1.0,
                            startSpot='P15' if t == me and gid == GEO_MATCH else f'P{t + 1}',
                            startSpotLabel=spots[t]))
    return dict(id=gid, map='Supreme Isthmus v2.1', gamemode=3, startTime=f'2035-01-{day:02d}T12:00:00Z',
                durationMs=frames * 1000 // 30, durationFrameCount=frames, engine='test-engine',
                gameVersion='test-game', averageOS=30.0, processing={'actionsParsed': True}, players=players,
                teams=[dict(teamID=p['teamID'], startSpot=p['startSpot'], startSpotLabel=p['startSpotLabel']) for p in players],
                allyTeams=[dict(gameID=gid, allyTeamID=a, won=a == 0) for a in range(2)])


def events_payload(match: dict) -> dict:
    gid, duration = match['id'], match['durationFrameCount']
    defs = definitions()
    ids = {d['definitionName']: d['definitionID'] for d in defs}
    out = dict(gameID=gid, unitDefinitions=defs, unitsCreated=[], unitsKilled=[], teamStats=[], extraStats=[],
               teamDiedEvents=[], factoryUnitCreated=[], commanderPositionUpdates=[], chatMessages=[])

    def create(team, name, seconds):
        uid = len(out['unitsCreated']) + 1
        out['unitsCreated'].append(dict(teamID=team, unitID=uid, definitionID=ids[name], frame=round(seconds * 30), completed=0))
        return uid

    def selfd(team, seconds):
        unit = next(e['unitID'] for e in out['unitsCreated'] if e['teamID'] == team and e['definitionID'] == ids['armcom'])
        out['unitsKilled'].append(dict(teamID=team, unitID=unit, definitionID=ids['armcom'], frame=round(seconds * 30),
                                       attackerTeam=None, attackerID=None, weaponDefinitionID=-10))

    for t in range(16):
        create(t, 'armcom', 0)
        create(t, 'armmex', 10)
        create(t, 'armwin', 20)
        rank = [0, 1, 2, 15, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14][t]
        count = rank + 1
        if gid == GEO_MATCH and t == 12:
            count = 0
        for i in range(count):
            create(t, 'armtank', 30 + i * 10)
        if gid == GEO_MATCH:
            if t == 12:
                for name, seconds in [('armgeo', 150), ('armmoho', 330), ('armageo', 390), ('armalab', 480), ('armmart', 630)]:
                    create(t, name, seconds)
                for i in range(5):
                    create(t, 'armllt', 510 + i * 10)
            elif t == 5:
                for name, seconds in [('armgeo', 120), ('armalab', 240), ('armack', 250), ('armmoho', 420), ('armageo', 600), ('armfus', 810)]:
                    create(t, name, seconds)
            elif t == 13:
                create(t, 'armalab', 210)
            elif t == 4:
                create(t, 'armalab', 600)
            elif t == 11:
                create(t, 'armap', 60)
                for i in range(6):
                    create(t, 'armthund', 700 + i * 10)
        elif t in (2, 5):
            create(t, 'armgeo', 120)
            create(t, 'armalab', 240)
            create(t, 'armack', 250)
        elif gid == FULL_MATCH and t == 14:
            create(t, 'armack', 250)
            create(t, 'armageo', 400)
            create(t, 'armgmm', 600)
        for frame in range(0, duration + 1, 450):
            tick = frame // 450
            sent = 500 if gid == GEO_MATCH and t == 12 and frame >= 8100 else 0
            if gid == GEO_MATCH and t == 4 and frame >= 33300:
                sent = 500
            out['teamStats'].append(dict(teamID=t, frame=frame, metalProduced=(20 + t) * frame / 30,
                energyProduced=(200 + t) * frame / 30, metalExcess=tick, energyExcess=2 * tick,
                damageDealt=(tick // 2) * 200, damageReceived=tick * 150, unitsProduced=count + 3,
                metalSent=sent, metalReceived=300 if t == 12 else 0, energySent=600, energyReceived=900,
                unitsReceived=1 if t == 12 and frame >= 9900 else 0))
            army = (t + 1) * 100
            out['extraStats'].append(dict(teamID=t, frame=frame, armyValue=army, ecoValue=200, defenseValue=100,
                totalValue=army + 300, buildPowerAvailable=200, buildPowerUsed=100, metalCurrent=100 + t, actions=tick * 30))
    if gid == FULL_MATCH:
        out['teamDiedEvents'] = [dict(teamID=1, frame=7200)]
    if gid == GEO_MATCH:
        selfd(12, 510)
        selfd(5, 270)
    return out


def _write(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(value, separators=(',', ':'), ensure_ascii=True) + '\n').encode()
    if path.name.endswith('.gz'):
        buffer = io.BytesIO()
        with gzip.GzipFile(filename='', fileobj=buffer, mode='wb', compresslevel=9, mtime=0) as stream:
            stream.write(data)
        data = buffer.getvalue()
    path.write_bytes(data)


def generate(destination: Path) -> None:
    from barcoach.events import MatchEvents
    from barcoach.metrics import compute_match_metrics
    destination = Path(destination)
    for gid, day, frames, me in [(SHORT_MATCH, 3, 10800, 3), (FULL_MATCH, 2, 32400, 3), (GEO_MATCH, 4, 36000, 12)]:
        match = match_payload(gid, day, frames, me=me)
        events = events_payload(match)
        _write(destination / 'matches' / gid / 'match.json.gz', match)
        _write(destination / 'matches' / gid / 'events.json.gz', events)
        if gid == FULL_MATCH:
            rows = compute_match_metrics(MatchEvents.from_payloads(match, events))
            _write(destination / 'golden' / (gid + '.json'), [[r.team_id, r.checkpoint_s, r.name, r.value] for r in rows])
    history = [match_payload(PROCESSED_8V8, 6, 32400, me=0, history=True),
               match_payload(UNPROCESSED_8V8, 7, 32400, me=0, history=True),
               match_payload(NON_8V8, 5, 10800, me=0, history=True)]
    history[1]['processing']['actionsParsed'] = False
    history[2]['gamemode'] = 1
    _write(destination / 'user_matches.json', history)
    _write(destination / 'game_events.json', events_payload(history[0]))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    generate(parser.parse_args().destination)
