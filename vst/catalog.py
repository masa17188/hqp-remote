"""All effects of the Analog Workshop: where they come from, their pictures, the knobs shown first and the recommended settings."""
import glob,os,re
import boot
from gramo import Gramo
H=os.path.dirname(os.path.abspath(__file__)); V=os.environ.get('HQPR_VST3') or r'C:\Program Files\Common Files\VST3'; V2=os.path.join(os.environ.get('LOCALAPPDATA') or H,'Programs','Common','VST3')
STATIONS=('fix','tube','tape','fun')
class F(str): pat=''
def find(pat): f=F(_find(pat)); f.pat=pat; return f
def _find(pat):
    for root in (os.path.join(H,'plugins'),V,V2):
        for f in sorted(glob.glob(os.path.join(glob.escape(root),pat))+glob.glob(os.path.join(glob.escape(root),'*',pat))):
            if os.path.isdir(f): f=next(iter(glob.glob(os.path.join(glob.escape(f),'Contents','x86_64-win','*.vst3'))),f)
            return f
    return os.path.join(V,pat)
STEPS=(1,2,3,4,6,8,10,15)
CH2=r'^(drive|bias|lpfreq|ogain|mode|drymix)[2-8]'
CATALOG={
 # ---- correction
 'nova':dict(st='fix',n=['去刺耳','De-harsh'],by='TDR Nova',pic='eq',d=['只在刺耳时才压，平时不动声音','Only acts while a band is harsh'],file=find('TDR*Nova.vst3'),url='https://www.tokyodawn.net/tdr-nova/',hide='selected|analyzer|display|solo|sidechain|dynamic_delta|channels|eq_auto',fixed={'eq_auto_gain':False},
   knobs=['band_3_frequency_hz','band_3_threshold_db','band_3_ratio','band_4_frequency_hz','band_4_threshold_db','band_4_ratio'],
   presets=[(['小提琴','Violin'],dict(band_3_frequency_hz=3000.,band_3_q=.8,band_3_dyn='On',band_3_threshold_db=-28.,band_3_ratio=1.4,band_3_attack_ms=8.,band_3_release_ms=140.,band_4_type='Bell',band_4_frequency_hz=6500.,band_4_q=.8,band_4_dyn='On',band_4_threshold_db=-36.,band_4_ratio=1.4,band_4_attack_ms=5.,band_4_release_ms=110.)),
            (['人声齿音','Sibilance'],dict(band_4_type='Bell',band_4_frequency_hz=7000.,band_4_q=1.2,band_4_dyn='On',band_4_threshold_db=-36.,band_4_ratio=1.9,band_4_attack_ms=1.,band_4_release_ms=60.)),
            (['老录音','Old records'],dict(band_3_frequency_hz=2500.,band_3_q=.7,band_3_dyn='On',band_3_threshold_db=-28.,band_3_ratio=1.5,band_3_attack_ms=15.,band_3_release_ms=200.,band_4_type='High S',band_4_frequency_hz=8000.,band_4_dyn='On',band_4_threshold_db=-40.,band_4_ratio=1.5,band_4_attack_ms=5.,band_4_release_ms=120.)),
            (['铜管','Brass'],dict(band_3_frequency_hz=2000.,band_3_q=.7,band_3_dyn='On',band_3_threshold_db=-26.,band_3_ratio=1.5,band_3_attack_ms=5.,band_3_release_ms=120.,band_4_type='Bell',band_4_frequency_hz=5000.,band_4_q=.8,band_4_dyn='On',band_4_threshold_db=-34.,band_4_ratio=1.5,band_4_attack_ms=5.,band_4_release_ms=120.))]),
 'zl':dict(own=1,st='fix',n=['动态均衡','Dynamic EQ'],by='ZL Equalizer 2',pic='peq',d=['低音过头、高音刺耳时才收，也能自己加 8 段','Acts only on boomy bass or harsh treble, up to 8 bands'],file=find('ZL*.vst3'),hide=r'external|learn|side_(swap|link)|static_gain|phase_flip|output_stereo|(?<!\d)(9|1\d|2[0-4])_',fixed={'bypass_bypass':False},
   knobs=['freq1_freq','threshold_db_1_threshold_db','target_gain1_target_gain','freq2_freq','threshold_db_2_threshold_db','target_gain2_target_gain'],
   presets=[(['收紧低音','Tight bass'],dict(filter_status1_filter_status='On',freq1_freq=70.,q1_q=.7,dynamic_on1_dynamic_on=True,target_gain1_target_gain=-6.,threshold_db_1_threshold_db=-22.,attack1_attack=30.,release1_release=250.)),
            (['去嗡声','De-boom'],dict(filter_status1_filter_status='On',freq1_freq=140.,q1_q=.9,dynamic_on1_dynamic_on=True,target_gain1_target_gain=-6.,threshold_db_1_threshold_db=-22.,attack1_attack=30.,release1_release=250.)),
            (['人声不糊','Clear voice'],dict(filter_status1_filter_status='On',freq1_freq=280.,q1_q=.8,dynamic_on1_dynamic_on=True,target_gain1_target_gain=-5.,threshold_db_1_threshold_db=-22.,attack1_attack=20.,release1_release=200.)),
            (['两头收','Both ends'],dict(filter_status1_filter_status='On',freq1_freq=80.,q1_q=.7,dynamic_on1_dynamic_on=True,target_gain1_target_gain=-5.,threshold_db_1_threshold_db=-22.,attack1_attack=30.,release1_release=250.,filter_status2_filter_status='On',filter_type2_filter_type='High Shelf',freq2_freq=6000.,q2_q=.7,dynamic_on2_dynamic_on=True,target_gain2_target_gain=-4.,threshold_db_2_threshold_db=-42.,attack2_attack=5.,release2_release=120.)),
            (['小提琴','Violin'],dict(filter_status1_filter_status='On',freq1_freq=3000.,q1_q=.8,dynamic_on1_dynamic_on=True,target_gain1_target_gain=-6.,threshold_db_1_threshold_db=-22.,attack1_attack=8.,release1_release=140.,filter_status2_filter_status='On',freq2_freq=6500.,q2_q=.8,dynamic_on2_dynamic_on=True,target_gain2_target_gain=-5.,threshold_db_2_threshold_db=-26.,attack2_attack=5.,release2_release=110.)),
            (['老录音','Old records'],dict(filter_status1_filter_status='On',freq1_freq=2500.,q1_q=.7,dynamic_on1_dynamic_on=True,target_gain1_target_gain=-6.,threshold_db_1_threshold_db=-24.,attack1_attack=15.,release1_release=200.,filter_status2_filter_status='On',filter_type2_filter_type='High Shelf',freq2_freq=8000.,q2_q=.7,dynamic_on2_dynamic_on=True,target_gain2_target_gain=-4.5,threshold_db_2_threshold_db=-26.,attack2_attack=5.,release2_release=120.))]),
 'kotelnikov':dict(st='fix',n=['透明压缩','Clean levelling'],by='TDR Kotelnikov',pic='comp',d=['深夜小声也听得清弱音','Quiet passages stay audible at night'],file=find('TDR*Kotelnikov.vst3'),url='https://www.tokyodawn.net/tdr-kotelnikov/',hide='gr_disp|delta|mode$|makeup|out_gain',lag=8,
   knobs=['threshold_db','ratio','attack_ms','release_rms_ms','soft_knee_db','peak_crest_db'],
   presets=[(['轻轻收','Light'],dict(threshold_db=-26.,ratio=1.5,soft_knee_db=6.,attack_ms=20.,release_rms_ms=300.)),(['深夜','Night'],dict(threshold_db=-34.,ratio=2.,soft_knee_db=8.,attack_ms=10.,release_rms_ms=400.)),(['很晚了','Late night'],dict(threshold_db=-40.,ratio=2.6,soft_knee_db=8.,attack_ms=8.,release_rms_ms=500.))]),
 'mjuc':dict(st='fix',n=['胆压缩','Tube levelling'],by='MJUC jr.',pic='altec',d=['带一点胆味的老式压缩','Vintage compressor with tube colour'],file=find('MJUCjr*.vst3'),url='https://klanghelm.com/contents/products/MJUCjr.html',hide='vumode|makeup',knobs=['compress'],
   presets=[(['轻','Light'],dict(compress=8.,timing='slow')),(['中','Medium'],dict(compress=14.,timing='auto')),(['重','Strong'],dict(compress=22.,timing='auto'))]),
 'soothe':dict(own=1,st='fix',n=['自动柔化','Auto smooth'],by='soothe',pic='violin',d=['自动找刺耳的频率','Finds harsh resonances by itself'],file=find('*soothe*.vst3'),miss='要购买'),
 # ---- tube
 'set':dict(st='tube',n=['单端胆','Single-ended'],by='Airwindows',pic='300b',d=['二次谐波为主，偏暖、偏厚','Mostly second harmonic: warm and full'],airwindows='SingleEndedTriode',vals=(0,0,0,1),pct='set',pct0=4,knobs=['triode','clas_ab','clas_b','dry_wet']),
 'pp':dict(st='tube',n=['推挽胆','Push-pull'],by='Airwindows Tube2',pic='kt88',d=['三次谐波为主，更有劲','Mostly third harmonic: more drive'],airwindows='Tube2',vals=(.5,.5),pct='pp',pct0=4,knobs=['input','tube']),
 'ivgi':dict(st='tube',n=['调音台味','Console'],by='Klanghelm IVGI',pic='console',d=['老调音台的饱和，很细腻','Subtle saturation of an old console'],file=find('IVGI2*.vst3'),url='https://klanghelm.com/contents/products/IVGI.html',hide='vumode|trim|output',knobs=['drive','asymmetry','freqresponse','crosstalklevel'],
   presets=[(['轻','Light'],dict(drive=4.)),(['中','Medium'],dict(drive=5.)),(['重','Strong'],dict(drive=6.)),(['偏厚','Fuller'],dict(drive=5.,asymmetry=8.5,freqresponse=-3.))]),
 'voxengo':dict(st='tube',n=['前级小胆','Preamp tube'],by='Voxengo Tube Amp',pic='ecc83',d=['单管前级，可调偏压','One preamp tube with bias control'],file=find('Tube Amp.vst3'),url='https://www.voxengo.com/product/tubeamp/',hide=CH2+'|oversmp|outsat|ogain',knobs=['drive_db','bias','lpfreq_hz','drymix'],
   presets=[(['轻','Light'],dict(drive_db=10.,bias=30.,lpfreq_hz='20.0k')),(['中','Medium'],dict(drive_db=14.,bias=40.,lpfreq_hz='20.0k')),(['重','Strong'],dict(drive_db=18.,bias=40.,lpfreq_hz='20.0k')),(['很重','Heavy'],dict(drive_db=22.,bias=40.,lpfreq_hz='20.0k')),(['暗一点','Darker'],dict(drive_db=14.,bias=40.,lpfreq_hz='12.0k'))],programs=1),
 'wavearts':dict(own=1,st='tube',n=['双级小胆','Two-stage tube'],by='Wave Arts',pic='ecc83b',d=['两级 12AX7 电路模型','Circuit model of two 12AX7 stages'],file=find('*Tube*Saturator*.vst3'),miss='要注册'),
 'valvola':dict(own=1,st='tube',n=['七种胆管','Seven tubes'],by='HoRNet Valvola',pic='el84',d=['七种管子随便换','Seven tube types'],file=find('*Valvola*.vst3'),miss='要注册'),
 'tubesim':dict(st='tube',n=['整机胆机','Whole amplifier'],by='moenium Tube Simulator',pic='amp',d=['电源和输出变压器一起模拟','Power supply and transformer included'],file=find('Tube*Sim*.vst3'),url='https://moenium.net/tube-simulator/',hide='output_db|auto_gain|level_match',fixed={'auto_gain':False,'level_match':False},knobs=['input_drive_db'],inv=1,pre=10,
   presets=[(['干净','Clean'],dict(input_drive_db=-6.)),(['标准','Reference'],dict(input_drive_db=0.)),(['温暖','Warm'],dict(input_drive_db=3.)),(['推大声','Driven'],dict(input_drive_db=6.)),(['推过头','Overdrive'],dict(input_drive_db=12.))]),
 'tessla':dict(own=1,st='tube',n=['输出变压器','Transformer'],by='TesslaSE mkIII',pic='trafo',d=['变压器的染色，很轻','Gentle transformer colour'],file=find('TesslaSEmkIII*.vst3'),url='https://varietyofsound.wordpress.com/downloads/',hide='^on$|^out$',knobs=['drive','col','sat_lim'],
   pre=8,
   presets=[(['标准','Standard'],dict(trafo=1.)),(['偏重','Strong'],dict(trafo=1.,drive=.4,sat_lim=0.)),(['很重','Heavy'],dict(trafo=1.,drive=.75,sat_lim=0.))]),
 # ---- tape
 'totape':dict(st='tape',n=['清爽磁带','Clean tape'],by='Airwindows ToTape8',pic='reel',d=['开盘机的饱和，不加嘶声','Reel-to-reel saturation without hiss'],airwindows='ToTape8',vals=(.5,.5,.5,0,0,.5,0,.3,.5),pct='tape',pct0=4,lag=6,knobs=['shape','bias','headbmp','flutter']),
 'chow':dict(st='tape',n=['真实开盘机','Real recorder'],by='CHOW Tape',pic='sony',d=['按索尼 TC-260 的物理模型','Physical model of a Sony TC-260'],file=find('CHOWTapeModel*.vst3'),hide='render|mix_group|output_gain|mid_side|stereo_|oversampling_mode',programs=1,autolag=1,knobs=['tape_drive','tape_saturation','tape_bias','tape_speed','flutter_depth','wow_depth'],
   presets=[(['索尼 TC-260','Sony TC-260'],'TC-260'),(['母带 30 英寸','30 ips master'],'30ips Glue'),(['扎实','Solid'],'Solid Tape II'),(['温暖','Warm'],'Warm Tape'),(['卡带味','Cassette'],'Cassette Like'),(['老带子','Old tape'],'Old Tape')]),
 'ferric':dict(own=1,st='tape',n=['磁带动态','Tape dynamics'],by='FerricTDS mkIII',pic='ampex',d=['磁带的压缩感，声音更凝聚','Tape compression that glues the sound'],file=find('FerricTDSmkIII*.vst3'),url='https://varietyofsound.wordpress.com/downloads/',hide='^on$|^trim$',programs=1,knobs=['dynamics','recovery','saturation','limiter','color','wf'],
   presets=[(['现代','Modern'],'modern tape'),(['老磁带','Vintage'],'vintage tape'),(['温暖','Warm'],'warm glue'),(['压缩','Compress'],'tape compressor'),(['两全','Balanced'],'best of both worlds')]),
 # ---- fun
 'vinyl':dict(st='fun',n=['黑胶','Vinyl'],by='Airwindows ToVinyl4',pic='stylus',d=['低频收拢，越旧高音越毛糙','Bass pulled to the centre, rougher top with age'],airwindows='ToVinyl4',vals=(0,0,.2,.1),knobs=['mid_hip','sidehip','h_limit','gv_wear'],
   presets=[(['新片','New'],dict(raw=(.05,.2,.15,.05))),(['常听','Played'],dict(raw=(.08,.3,.35,.25))),(['旧片','Old'],dict(raw=(.12,.4,.5,.5))),(['磨损','Worn'],dict(raw=(.2,.5,.7,.85)))]),
 'cassette':dict(own=1,st='fun',n=['老卡带','Cassette'],by='RealCassette',pic='cassette',d=['八盘真实卡带','Eight real cassettes'],file=find('*Real*Cassette*.vst3'),miss='要领取'),
 'gramo':dict(st='fun',n=['留声机','Gramophone'],by='Gramophony',pic='gramophone',d=['窄窄的声音，微微走音','Narrow sound with a slight wobble'],native=Gramo,knobs=['compress','tone','vibrato','rate','mix'],
   presets=[(['百年老机','1920s'],dict(compress=.12,tone=1500.,vibrato=.012,rate=1.3,mix=0.)),(['收音机','Radio'],dict(compress=.25,tone=2200.,vibrato=0.,rate=2.,mix=.15)),(['淡淡的','Faint'],dict(compress=.3,tone=2000.,vibrato=.004,rate=1.3,mix=.5))]),
 'derez':dict(st='fun',n=['早期数码','Early digital'],by='Airwindows DeRez3',pic='sampler',d=['低位深、低采样率的颗粒感','The grain of early samplers'],airwindows='DeRez3',vals=(.5,.5,1),knobs=['rate','rez','dry_wet'],
   presets=[(['细颗粒','Fine'],dict(raw=(.9,.8,1.))),(['采样机','Sampler'],dict(raw=(.8,.65,1.))),(['游戏机','Console game'],dict(raw=(.6,.4,1.)))]),
}
# recommended combinations: station -> (effect, preset number or strength in %)
LATER=('soothe','wavearts','valvola','cassette')   # need an account or money: not shown; take one out of this list to use it
for _i in LATER: CATALOG.pop(_i)
for _v in CATALOG.values():
    if 'airwindows' in _v: _v['file']=find('Airwindows Consolidated.vst3')
if not boot.avx2(): CATALOG.pop('zl')
# a list means: the first one of them that is installed
COMBOS=[(['小提琴更柔','Softer violin'],dict(fix=[('nova',0),('zl',4)],tube=('set',3))),(['爵士人声','Jazz vocals'],dict(tube=('set',6),tape=('totape',3))),(['老录音修饰','Old recordings'],dict(fix=[('nova',2),('zl',5)],tape=('chow',0))),
 (['黑胶之夜','Vinyl evening'],dict(tube=('pp',3),fun=('vinyl',1))),(['深夜细听','Late night'],dict(fix=('kotelnikov',1),tube=('set',3))),(['开盘母带','Master tape'],dict(tape=('chow',1))),(['百年留声机','Gramophone'],dict(fun=('gramo',0)))]
for _k,_v in CATALOG.items(): _v['id']=_k
W={'threshold':'门槛','ratio':'力度','attack':'启动','release':'恢复','gain':'增益','freq':'频率','frequency':'频率','q':'宽窄 Q','type':'类型','dyn':'动态','active':'启用','split':'只压这一段','drive':'驱动','bias':'偏压','mix':'混合','dry':'原声','wet':'效果','quality':'精度','order':'陡度','status':'开关','target':'动态增益','knee':'软硬','depth':'深浅','rate':'快慢','speed':'带速','saturation':'饱和','compression':'压缩','amount':'程度','variance':'变化','tone':'音色','bass':'低音','treble':'高音','thickness':'带厚','spacing':'带距','azimuth':'磁头角度','drift':'漂移'}
FULL={'soft_knee_db':'柔和度','peak_crest_db':'峰值余量','release_rms_ms':'恢复','release_peak_ms':'峰值恢复','attack_ms':'启动','threshold_db':'门槛','sc_hp_freq_hz':'低音不参与','sc_hp_slope':'低音陡度','sc_stereo_diff':'声道独立','dry_mix_db':'原声混合','dry_wet':'混合','dry_mix':'原声混合','dry_mix_mode':'混合方式','compress':'压缩','timing':'速度','triode':'单端量','clas_ab':'甲乙类','clas_b':'乙类','input':'输入','tube':'胆味','asymmetry':'不对称','freqresponse':'冷暖','crosstalklevel':'声道串音','relaxed':'放松响应','drive_db':'驱动','lpfreq_hz':'高音上限','drymix':'原声混合','mode':'电路','input_drive_db':'推动','col':'音色','sat_lim':'饱和/限幅','trafo':'变压器','shape':'饱和形状','tilt':'倾斜','flutter':'抖晃','flutspd':'抖晃快慢','headbmp':'磁头低音','headfrq':'低音位置','output':'输出','dynamics':'动态','recovery':'恢复','limiter':'限幅','color':'音色','wf':'抖晃','hr':'HR','mid_hip':'中间低切','sidehip':'两侧低切','h_limit':'高音限制','gv_wear':'唱针磨损','rate':'采样率','rez':'位深','tape_drive':'驱动','tape_saturation':'饱和','tape_bias':'偏磁','tape_speed':'带速','tape_mode':'算法','playhead_gap':'磁头缝隙','flutter_depth':'抖晃','wow_depth':'慢抖','wide_band_gain_db':'增益','output_gain_db':'输出增益','freq_response':'冷暖','filter_structure_filter_structure':'滤波方式','lookahead_lookahead':'预读','auto_gain_auto_gain':'自动增益','gain_scale_gain_scale':'总力度','output_gain_output_gain':'输出增益','chew_freq':'次数','input_cut_makeup':'补回被切部分','tone_transition_frequency':'分界频率','degrade_point1x':'细微档','input_filters_on_off':'两头滤波','input_low_cut':'低切','input_high_cut':'高切'}
GR={'compress':'压限','tone':'音调','vibrato':'抖晃','rate':'抖晃快慢','mix':'原声混合'}
def label(i,k,name):
    if i=='gramo': z=GR[k]
    elif k in FULL: z=FULL[k]
    else:
        q=re.sub(r'^(band_\d|hp|lp|wide_band|input|compression|loss|wow|flutter|degrade|chew|tone|tape)_','',k) if i in ('nova','chow') else re.sub(r'\d+','',k); q=q[:len(q)//2] if i=='zl' and q[:len(q)//2]==q[len(q)//2+1:] else q
        z='开关' if q=='on_off' else ' '.join(dict.fromkeys(W.get(t,'') for t in q.split('_') if W.get(t))) or name
        if i=='zl': z={'filter_status':'开关','filter_type':'类型','order':'陡度','lrmode':'声道','freq':'频率','gain':'增益','target_gain':'动态增益','q':'宽窄 Q','dynamic_on':'动态','dynamic_bypass':'暂停动态','dynamic_relative':'相对门槛','threshold_db_':'门槛','threshold_db':'门槛','knee_width':'柔和度','attack':'启动','release':'恢复','dynamic_rms_length':'平均时间','dynamic_rms_mix':'平均比例','dynamic_smooth':'平滑','side_filter_type':'检测类型','side_order':'检测陡度','side_freq':'检测频率','side_q':'检测 Q'}.get(re.sub(r'_+$','',q),z)
    e=re.sub(r'\s+',' ',str(name)).strip(); e=re.sub(r'\bClas\b','Class',e)
    if i=='zl': e=re.sub(r'\s*\(dB\)','',re.sub(r'\s*\d+$','',e))
    return [z,e]
def group(i,k):
    if i=='nova':
        m=re.match(r'band_(\d)',k)
        return ['低频','中低','中高','高频'][int(m[1])-1] if m else {'hp':'低切','lp':'高切','wi':'整体压缩'}.get(k[:2],'整机')
    if i=='zl':
        m=re.search(r'(?<!\d)([1-8])(?!\d)',k); return f'第 {m[1]} 段' if m else '整机'
    if i=='chow':
        for a,b in (('input','输入'),('tone','音色'),('compression','压缩'),('loss','磁头'),('tape_spa','磁头'),('tape_thi','磁头'),('tape_spe','磁头'),('playhead','磁头'),('azimuth','磁头'),('tape','磁带'),('wow','抖晃'),('flutter','抖晃'),('degrade','老化'),('chew','卷带')):
            if k.startswith(a): return b
        return '整机'
    return '全部'
