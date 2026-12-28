"""Sound design for beat-cut edits, synthesized from sines and noise with the motion-mode shapes.

Hits, whooshes, a riser and a one-bar bed loop. No samples, no existing music.
"""
from __future__ import annotations

# motion is imported inside the functions: motion -> render -> sound would be a cycle

RATE = 48000
_STEREO = f'aformat=sample_fmts=fltp:sample_rates={RATE}:channel_layouts=stereo'
HIT_SECONDS, RISER_SECONDS = 0.35, 1.0
WHOOSH_LEAD = 0.26          # the whoosh peaks just before its cut
NOTES = (110.0, 110.0, 164.81, 130.81)


def _tone(expr, seconds):
    return f"aevalsrc=exprs='{expr}':s={RATE}:d={seconds:.4f}"


def _noise(seed, seconds, shape, envelope):
    return (f'anoisesrc=r={RATE}:a=0.5:seed={seed}:d={seconds:.4f},{shape},asetnsamples=n=128,'
            f"volume=volume='{envelope}':eval=frame")


def _hit(out):
    from . import motion
    # the kick body plus a short click, so it also reads on a phone speaker
    body = motion.kick_expr(0.8).replace('u', 't')
    return [_tone(f'{body}+0.3*exp(-t*90)*(random(0)*2-1)', HIT_SECONDS) + f',{_STEREO}{out}']


def _whoosh(out):
    from . import motion
    return [_noise(11, motion.WHOOSH_SECONDS, motion.WHOOSH_SHAPE, motion.WHOOSH_ENVELOPE.replace('u', 't')) + f',{_STEREO}{out}']


def _riser(out):
    from . import motion
    tone, noise = motion.sweep_exprs(RISER_SECONDS)
    return [_tone(tone.replace('u', 't'), RISER_SECONDS) + '[rt]',
            _noise(13, RISER_SECONDS, 'highpass=f=1800', noise.replace('u', 't')) + '[rn]',
            f'[rt][rn]amix=inputs=2:duration=first:normalize=0,{_STEREO}{out}']


def _bed(bpm, total, out):
    """One bar of four beats (kick, off-beat hat, back-beat clap, bass) looped over ``total`` samples."""
    from . import motion
    beat = 60.0 / bpm
    bar = 4 * beat
    def at(start, length, body):
        return f'between(t,{start:.5f},{start + length:.5f})*' + body.replace('u', f'(t-{start:.5f})')
    tones, hats, claps = [], [], []
    for i, note in enumerate(NOTES):
        start = i * beat
        tones.append(at(start, min(0.35, beat * 0.9), motion.kick_expr(0.55)))
        tones.append(at(start + beat / 2, beat * 0.45,
                        f'0.2*min(1,u*80)*exp(-u*6)*(sin(2*PI*{note}*u)+0.5*sin(4*PI*{note}*u))'))
        hats.append(at(start + beat / 2, 0.06, '0.5*exp(-u*70)'))
        if i % 2:
            claps.append(at(start, 0.14, '0.55*exp(-u*28)'))
    return [_tone('+'.join(tones), bar) + '[bt]',
            _noise(21, bar, 'highpass=f=7000', '+'.join(hats)) + '[bh]',
            _noise(22, bar, 'highpass=f=900,lowpass=f=4500', '+'.join(claps)) + '[bc]',
            f'[bt][bh][bc]amix=inputs=3:duration=first:normalize=0,{_STEREO},atrim=end_sample={round(bar * RATE)},'
            f'aloop=loop=-1:size={round(bar * RATE)},atrim=end_sample={total},asetpts=N/SR/TB{out}']


def parts(design, cuts, whoosh_cuts, total, bed):
    """(filter chains, labels) of the design's effects and bed over ``total`` samples."""
    level = float(design.get('level', 1.0))
    chains, labels = [], []

    def place(name, source, times, gain):
        times = sorted(t for t in times if 0 <= t < total / RATE)
        if not times or gain <= 0:
            return
        chains.extend(source(f'[{name}]'))
        if len(times) > 1:
            chains.append(f'[{name}]asplit={len(times)}' + ''.join(f'[{name}{i}]' for i in range(len(times))))
        for i, t in enumerate(times):
            tap = f'[{name}{i}]' if len(times) > 1 else f'[{name}]'
            chains.append(f'{tap}volume={gain:.3f},adelay={round(t * 1000)}:all=1,apad,atrim=end_sample={total}[{name}p{i}]')
            labels.append(f'[{name}p{i}]')

    if design.get('hits'):
        place('hit', _hit, cuts, 0.7 * level)
    place('who', _whoosh, [max(0.0, t - WHOOSH_LEAD) for t in whoosh_cuts], 0.55 * level)
    if design.get('riser') is not None:
        place('ris', _riser, [max(0.0, design['riser'] - RISER_SECONDS)], 0.9 * level)
    if bed and level > 0:
        chains.extend(_bed(design.get('bpm', 120), total, '[bedraw]'))
        chains.append(f'[bedraw]volume={0.55 * level:.3f}[bed]')
        labels.append('[bed]')
    return chains, labels
