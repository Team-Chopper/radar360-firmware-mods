# Home Assistant template rendered via POST /api/template -> "P,G,SOC,C,B" (integers, W / %)
#  P = solar production, G = grid (+import / -export), SOC = battery %, C = home consumption,
#  B = battery (+discharge / -charge). kW sensors are converted to W. Grid/battery sign
#  conventions are picked per poll from the energy balance P + G + B = C (sonnen convention preferred,
#  another combination must fit better by 50 W).
E = dict(P='sensor.sonnenbatterie_353663_state_production',
         G='sensor.sonnenbatterie_353663_state_grid_inout',
         S='sensor.sonnenbatterie_353663_state_battery_percentage_user',
         C='sensor.power_consumption_real',
         B='sensor.battery_in_out_power')

def template(e=E):
    t = ("{%macro w(e)%}{{states(e)|float(0)*(1000 if state_attr(e,'unit_of_measurement')|lower=='kw' else 1)}}{%endmacro%}")
    for k in 'PGCB':
        t += "{%%set %s=w('%s')|float%%}" % (k.lower(), e[k])
    t += "{%%set s=states('%s')|float(0)%%}" % e['S']
    t += ("{%set n=namespace(r=-1,g=0,b=0)%}{%for x in [-1,1]%}{%for y in [1,-1]%}"
          "{%set r=(p+x*g+y*b-c)|abs%}{%if n.r<0 or r+50<n.r%}{%set n.r=r%}{%set n.g=x*g%}{%set n.b=y*b%}{%endif%}"
          "{%endfor%}{%endfor%}"
          "{{p|round|int}},{{n.g|round|int}},{{s|round|int}},{{c|round|int}},{{n.b|round|int}}")
    return t

def body(e=E):
    t = template(e)
    assert '"' not in t and '\\' not in t
    return '{"template":"' + t + '"}'
