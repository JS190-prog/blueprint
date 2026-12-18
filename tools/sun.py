"""Solar position for a film site, and conversion to Blender scene angles.

Usage: python tools/sun.py at --lat 37.5 --lon 127 --when 2026-06-21T14:00+09:00 --north 0 --basis
       python tools/sun.py day --lat 37.5 --lon 127 --date 2026-12-21 --tz +09:00

Longitude is east-positive. North is clockwise from plan +y to true north;
plan +x is clockwise from +y. Both builders use 0 = +x, 90 = +y,
counterclockwise, for the direction *to* the sun. Angles are degrees.
NOAA/Meeus low-precision solar coordinates, with NOAA standard refraction
(sea-level atmosphere); weather and terrain alter actual visibility. Near zenith
azimuth is undefined. Intended for 1950-2100, not surveying or navigation.
Sunrise/sunset use apparent upper limb (geometric centre elevation -0.833 deg).
Sources: https://gml.noaa.gov/grad/solcalc/calcdetails.html and
https://docs.nlr.gov/docs/fy08osti/34302.pdf (NREL example, page 37:
2003-10-17 12:30:30 -07, 39.742476, -105.1786, azimuth 194.34024,
apparent zenith 50.11162; pressure 820 mbar, temperature 11 C).
"""
import argparse
import datetime as dt
import json
import math
import sys

R = math.radians
D = math.degrees

def solar(lat, lon, when, refract=True):
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError('latitude or longitude out of range')
    if when.tzinfo is None or when.utcoffset() is None:
        raise ValueError('time must include a UTC offset')
    if not 1950 <= when.year <= 2100:
        raise ValueError('year must be 1950-2100')
    utc = when.astimezone(dt.timezone.utc)
    jd = utc.timestamp() / 86400 + 2440587.5
    t = (jd - 2451545) / 36525
    L = (280.46646 + t * (36000.76983 + t * .0003032)) % 360
    m = R(357.52911 + t * (35999.05029 - .0001537*t))
    ecc = .016708634 - t*(.000042037 + .0000001267*t)
    c = (1.914602-t*(.004817+.000014*t))*math.sin(m) + (.019993-.000101*t)*math.sin(2*m) + .000289*math.sin(3*m)
    omega = 125.04 - 1934.136*t
    lam = R(L+c-.00569-.00478*math.sin(R(omega)))
    ob = R(23+(26+(21.448-t*(46.815+t*(.00059-t*.001813)))/60)/60 + .00256*math.cos(R(omega)))
    dec = math.asin(math.sin(ob)*math.sin(lam))
    y = math.tan(ob/2)**2
    eq = 4*D(y*math.sin(2*R(L))-2*ecc*math.sin(m)+4*ecc*y*math.sin(m)*math.cos(2*R(L))-.5*y*y*math.sin(4*R(L))-1.25*ecc*ecc*math.sin(2*m))
    minutes = utc.hour*60+utc.minute+utc.second/60+utc.microsecond/60000000
    ha = R(((minutes+eq+4*lon) % 1440)/4-180)
    phi = R(lat)
    elevation = D(math.asin(max(-1, min(1, math.sin(phi)*math.sin(dec)+math.cos(phi)*math.cos(dec)*math.cos(ha)))))
    az = (D(math.atan2(math.sin(ha), math.cos(ha)*math.sin(phi)-math.tan(dec)*math.cos(phi)))+180)%360
    h = elevation
    if refract:
        if h > 85: correction = 0
        elif h > 5:
            q = math.tan(R(h)); correction = (58.1/q-.07/q**3+.000086/q**5)/3600
        elif h > -.575: correction = (1735+h*(-518.2+h*(103.4+h*(-12.79+h*.711))))/3600
        else: correction = -20.772/math.tan(R(h))/3600 if h > -90 else 0
        elevation += correction
    return az, elevation

def scene_angles(lat, lon, when, north, convention='apartment'):
    """North is clockwise from plan +y to true north; return builder azimuth/elevation."""
    if convention not in ('apartment', 'villa') or not math.isfinite(north):
        raise ValueError('invalid convention or north')
    az, el = solar(lat, lon, when)
    return (90 - north - az) % 360, el

def offset(s):
    import re
    if not re.fullmatch(r'[+-]\d\d:\d\d', s): raise ValueError('timezone must be an offset such as +09:00')
    h, m = map(int, s[1:].split(':'))
    if h > 23 or m > 59: raise ValueError('invalid timezone offset')
    return dt.timezone((1 if s[0]=='+' else -1)*dt.timedelta(hours=h, minutes=m))

def selftest():
    a,e = solar(39.742476,-105.1786,dt.datetime.fromisoformat('2003-10-17T12:30:30-07:00'))
    assert abs(a-194.34024)<.05 and abs(e-(90-50.11162))<.05, (a,e)
    a,e = solar(0,0,dt.datetime.fromisoformat('2026-03-20T12:07:00+00:00'))
    assert abs(e-90)<.5
    w=dt.datetime.fromisoformat('2003-10-17T12:30:30-07:00')
    a,_=solar(39.742476,-105.1786,w)
    assert abs(scene_angles(39.742476,-105.1786,w,30)[0] - ((60-a)%360)) < 1e-9
    print('selftest: PASS (NREL azimuth and elevation; equinox noon)')

def main(argv=None):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    p=argparse.ArgumentParser(); p.add_argument('--selftest', action='store_true')
    sub=p.add_subparsers(dest='command')
    for name in ('at','day'):
        q=sub.add_parser(name); q.add_argument('--lat',type=float,required=True); q.add_argument('--lon',type=float,required=True); q.add_argument('--format',choices=('text','json'),default='text')
        if name=='at':
            q.add_argument('--when',required=True); q.add_argument('--north',type=float,required=True); q.add_argument('--north-source',default='user supplied'); q.add_argument('--convention',choices=('apartment','villa'),default='apartment'); q.add_argument('--basis',action='store_true'); q.add_argument('--allow-night',action='store_true')
        else:
            q.add_argument('--date',required=True); q.add_argument('--tz',required=True); q.add_argument('--step',type=int,default=60)
    try:
        args=p.parse_args(argv)
        if args.selftest: selftest(); return 0
        if not args.command: p.error('choose at, day, or --selftest')
        if args.command=='at':
            w=dt.datetime.fromisoformat(args.when); a,e=solar(args.lat,args.lon,w)
            if e < 0 and not args.allow_night: raise ValueError('sun is below the horizon; use --allow-night')
            s,_=scene_angles(args.lat,args.lon,w,args.north,args.convention)
            result={'true_az':a,'true_el':e,'scene_az':s,'scene_el':e,'convention':args.convention,'flags':f'--sun_az {s:.4f} --sun_el {e:.4f}'}
            if args.convention == 'villa': result['flags_note']='Apartment flags; villa aim_sun takes azimuth directly and uses --sun_el.'
            if args.basis: result['basis']={'lat':args.lat,'lon':args.lon,'when':w.isoformat(),'north':args.north,'north_source':args.north_source,'algorithm':'NOAA/Meeus with NOAA standard refraction','computed':dict(result)}
            if args.format=='json': print(json.dumps(result,ensure_ascii=False,indent=2))
            else:
                print(f'True az/el: {a:.4f} / {e:.4f}\nScene az/el ({args.convention}): {s:.4f} / {e:.4f}\n{result["flags"]}')
                if 'flags_note' in result: print(result['flags_note'])
                if args.basis: print(json.dumps(result['basis'],ensure_ascii=False,indent=2))
        else:
            if not 1 <= args.step <= 1440: raise ValueError('step must be 1-1440 minutes')
            day=dt.date.fromisoformat(args.date); start=dt.datetime.combine(day,dt.time(),offset(args.tz)); rows=[]
            for minute in range(0,1440,args.step):
                w=start+dt.timedelta(minutes=minute); a,e=solar(args.lat,args.lon,w); rows.append({'time':w.isoformat(),'az':a,'el':e})
            events=[]; prev=solar(args.lat,args.lon,start,False)[1]+.833
            for minute in range(1,1441):
                w=start+dt.timedelta(minutes=minute); cur=solar(args.lat,args.lon,w,False)[1]+.833
                if (prev<0<=cur) or (prev>=0>cur):
                    fraction=-prev/(cur-prev); event=w-dt.timedelta(minutes=1-fraction)
                    events.append({'event':'sunrise' if cur>prev else 'sunset','time':event.isoformat(timespec='seconds')})
                prev=cur
            result={'events':events,'samples':rows}
            if args.format=='json': print(json.dumps(result,indent=2))
            else:
                print('Sunrise/sunset: '+(', '.join(x['event']+' '+x['time'] for x in events) or 'none on this date'))
                print('Time                      Azimuth  Elevation')
                for row in rows: print(f"{row['time']}  {row['az']:7.2f}  {row['el']:9.2f}")
        return 0
    except (ValueError, OverflowError) as exc:
        print(f'error: {exc}',file=sys.stderr); return 2

if __name__=='__main__':
    sys.exit(main())
