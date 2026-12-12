from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
import hashlib, json, re, subprocess, math, bisect
ROOT=Path.cwd(); SRC=ROOT/'work/videos'; OUT=ROOT/'out/OP012_Three_Shapes_AI_Enhanced_2x.mp4'
LOG=next((ROOT/'upload').glob('*012129*.txt')).read_text(encoding='utf-8-sig')
W,H=1280,720
BG='#10202d'; PANEL='#193244'; WHITE='#f4f8fc'; MUTED='#b5c9d7'; TEAL='#73e3c4'; GOLD='#ffd58b'
FONT={}
def f(n,b=False):
    if (n,b) not in FONT: FONT[n,b]=ImageFont.truetype('/usr/share/fonts/opentype/noto/NotoSansCJK-'+('Bold' if b else 'Regular')+'.ttc',n,index=0)
    return FONT[n,b]
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def val(t,pat): return re.search(pat,t,re.M)[1]
def record(t,key): return json.loads(val(t,rf'^{key}: PASS (\{{.*\}})'))
def build_case(shape,jp,filename):
    t=LOG.split('=== VIDEO_CASE: '+shape+'_01 ===')[1].split('VIDEO_CASE_PASS:')[0]
    ai=json.loads(val(t,r'^AI_PROFILE_SELECTED: (\{.*?\}) ')); video=record(t,'CONTINUOUS_VIDEO')
    assert ai['prediction']==shape and ai['steps']==0 and ai['confidence']>=.8
    assert sha(SRC/filename)==video['sha256'] and video['frames']==976 and video['fps']==10
    n=int(val(t,r'^PHYSICS_STEPS: (\d+)'))
    transport=record(t,'TRANSPORT_AND_STOP'); retention=record(t,'LIFT_RETENTION_GATE')
    hold=record(t,'LONG_HOLD_GATE'); pre=record(t,'PRE_RELEASE_GATE'); place=record(t,'PLACEMENT_GATE')
    approach=float(val(t,r'^APPROACH_TRAVEL_M: ([\d.]+)'))
    err=json.loads(val(t,r'PICK_ERROR_M: (\[.*?\])'))
    lower=min(range(1,2001),key=lambda i:abs((i/2000)**2*(3-2*i/2000)-pre['lower_path_fraction']))
    assert abs((lower/2000)**2*(3-2*lower/2000)-pre['lower_path_fraction'])<1e-12
    reverse=transport['bilateral_samples']-int((1+30+2+5)/.002)
    fixed=[500,1500,350,1000,300,1500,1500] # settle, arm approach, align, close, grasp hold, lift, hold lift
    tail=[250,1000,500,1500,1500] # pre-release, release, settle, retreat, final hold
    approach_steps=n-transport['bilateral_samples']-lower-sum(fixed)-sum(tail)
    assert approach_steps>1750 and (approach_steps-1750)%50==0
    phases=[
       ('初期認識・静止',1000,'AI認識・制御方式選択','初期形状判定 PASS','車輪指令：0','形状一致・信頼度80%以上が条件','静止状態を確認してから走行'),
       ('対象物へ接近',approach_steps-1750,'AI許可＋RGB-D距離制御','AIゲート：許可（試験記録）','車輪指令：前進','形状確認周期：0.1秒','前後残差12 mm以下で停止指令'),
       ('接近停止',750,'RGB-D距離で正常停止','AIゲート：接近試験PASS','車輪指令：0',f'接近移動量（停止後） {approach*1000:.1f} mm',f'停止時X誤差（評価） {err[0]*1000:.1f} mm'),
       ('静止・把持前確認',fixed[0],'停止確認＋RGB-D位置推定','把持前にAIを再確認','車輪指令：0','停止中に形状を再判定','アーム動作は停止時のみ許可'),
       ('アーム接近・位置合わせ',fixed[1]+fixed[2],'逆運動学（IK）で位置制御','AI選択済みの形状別制御','車輪指令：0','RGB-D推定位置へ接近','位置合わせ後に把持許可'),
       ('把持・両指接触確認',fixed[3]+fixed[4],'グリッパー・接触力監視','形状別制御を継続','車輪指令：0','両指接触を確認','接触不足時は持ち上げ禁止'),
       ('持ち上げ・保持確認',fixed[5]+fixed[6],'IK・保持状態監視','新規AI推論なし','車輪指令：0',f'リフト最小量（試験値） {retention["lift_min_m"]*1000:.1f} mm','落下・滑り・接触力を監視'),
       ('搬送前保持試験',15500,'把持力・高さ変化監視','新規AI推論なし','車輪指令：0','30秒の長時間保持試験',f'高さ変動（試験値） {hold["max_height_change_m"]*1000:.3f} mm'),
       ('搬送先へ後退走行',reverse,'台車位置による距離制御','新規AI推論なし','車輪指令：後退','残り距離2 mm以下で停止指令','把持状態を継続監視'),
       ('搬送停止',1000,'台車位置で正常停止','新規AI推論なし','車輪指令：0',f'搬送距離（試験値） {transport["distance_m"]:.3f} m',f'停止位置誤差（評価） {transport["destination_base_error_m"]*1000:.2f} mm'),
       ('アーム旋回',2500,'IK・停止インターロック','新規AI推論なし','車輪指令：0','搬送先にアームを旋回','停止・把持状態を監視'),
       ('下降・配置前確認',lower+tail[0],'形状別幾何・隙間監視','AI選択済みの形状別制御','車輪指令：0',f'解放前隙間（試験値） {pre["bottom_gap_m"]*1000:.2f} mm','位置・隙間の条件を確認'),
       ('解放・静置・退避',sum(tail[1:4]),'グリッパー・IK制御','新規AI推論なし','車輪指令：0','対象物の支持・解放を確認','アームを安全な位置へ退避'),
       ('最終保持・配置確認',tail[4],'配置位置・安定性の確認','新規AI推論なし','車輪指令：0',f'配置誤差（試験値） {place["xy_error_m"]*1000:.2f} mm','連続ミッション試験結果：PASS')
    ]
    ends=[]; pos=0
    for row in phases:
        pos+=row[1];ends.append(pos)
    assert pos==n and n//50+2==video['frames']
    assert all(k in t for k in ['AI_APPROACH_AND_STOP: PASS','AI_DISPATCH_GATE: PASS','PLACEMENT_GATE: PASS','OP010_RESULT: PASS_CONTINUOUS_MISSION'])
    print(shape, 'phase_end_steps',ends,flush=True)
    return ai,phases,ends,n

def draw_panel(i,shape,jp,ai,phase,group):
    im=Image.new('RGB',(W,H),BG); d=ImageDraw.Draw(im)
    def txt(x,y,s,sz=22,c=WHITE,b=False):
        d.text((x,y),s,font=f(sz,b),fill=c)
    def box(y,h): d.rounded_rectangle((833,y,1264,y+h),radius=14,fill=PANEL)
    txt(20,12,'PAI | 移動ハンド統合  3形状搬送',28,b=True)
    txt(910,16,'MuJoCo / 2倍速',25,TEAL,True)
    txt(20,54,f'{i}/3  {jp}  {shape.upper()}',21,MUTED,True)
    d.rounded_rectangle((16,85,816,685),radius=10,fill='#000')
    box(84,132)
    txt(850,94,'AI形状認識（開始時の記録）',21,MUTED)
    txt(850,127,jp+'   '+shape.upper(),29,WHITE,True)
    txt(850,170,f'信頼度 {ai["confidence"]:.2%}   基準 ≥80%',25,TEAL,True)
    box(227,137)
    txt(850,237,'動作状態',19,MUTED)
    txt(850,265,phase[0],26,WHITE,True)
    txt(850,306,phase[2],21,GOLD,True)
    box(375,128)
    txt(850,385,'AIの関与・車輪指令',19,MUTED)
    txt(850,418,phase[3],21,TEAL if '許可' in phase[3] or 'PASS' in phase[3] else WHITE,True)
    txt(850,453,phase[4],23,WHITE,True)
    box(514,171)
    txt(850,524,'停止条件・試験記録',19,MUTED)
    txt(850,557,phase[5],19,WHITE,True)
    txt(850,594,phase[6],19,TEAL if 'PASS' in phase[6] else WHITE)
    txt(850,638,'逐次信頼度・距離値は未表示',17,MUTED)
    txt(20,690,'工程表示：実行コードと試験ログから復元 ／ 実機未接続',17,MUTED)
    txt(835,690,'数値は試験ログの記録値',17,MUTED)
    # Text must fit right panel.
    for s,size,b in [(phase[0],26,True),(phase[2],21,True),(phase[3],21,True),(phase[4],23,True),(phase[5],19,True),(phase[6],19,False)]:
        assert d.textlength(s,font=f(size,b))<=402,(s,d.textlength(s,font=f(size,b)))
    return im

cmd=['ffmpeg','-y','-v','error','-f','rawvideo','-pixel_format','rgb24','-video_size',f'{W}x{H}','-framerate','20','-i','-','-an','-c:v','libx264','-threads','4','-preset','veryfast','-crf','19','-pix_fmt','yuv420p','-movflags','+faststart',str(OUT)]
enc=subprocess.Popen(cmd,stdin=subprocess.PIPE)
count=0
try:
    for i,(shape,jp,file) in enumerate([('cube','立方体','OP009_Candidate.mp4'),('cylinder','円柱','OP009A_Candidate.mp4'),('sphere','球体','OP009B_Candidate.mp4')],1):
        ai,phases,ends,n=build_case(shape,jp,file)
        panels=[draw_panel(i,shape,jp,ai,p,k) for k,p in enumerate(phases)]
        dec=subprocess.Popen(['ffmpeg','-v','error','-i',str(SRC/file),'-vf','scale=800:600:flags=lanczos','-f','rawvideo','-pix_fmt','rgb24','-'],stdout=subprocess.PIPE)
        for j in range(976):
            data=dec.stdout.read(800*600*3); assert len(data)==800*600*3
            step=min(j*50,n)
            # Frames are from step 0, every 50 steps, and the forced final frame.
            # At an exact phase boundary, the frame still records the phase just completed.
            k=min(bisect.bisect_left(ends,step),len(phases)-1)
            im=panels[k].copy(); im.paste(Image.frombytes('RGB',(800,600),data),(16,85))
            d=ImageDraw.Draw(im); d.text((530,54),f'シミュレーション時刻 {step*.002:05.1f} s',font=f(20),fill=MUTED)
            if i==1 and j in (30,135,700,975): im.save(ROOT/f'work/enhanced_preview_{j}.png')
            enc.stdin.write(im.tobytes()); count+=1
        assert dec.stdout.read(1)==b'' and dec.wait()==0
    enc.stdin.close(); assert enc.wait()==0
except:
    enc.kill(); raise
info=json.loads(subprocess.check_output(['ffprobe','-v','error','-count_frames','-show_streams','-of','json',str(OUT)]))['streams'][0]
assert count==2928 and info['nb_read_frames']=='2928' and info['r_frame_rate']=='20/1' and abs(float(info['duration'])-146.4)<.001
print('VIDEO_VALIDATION: PASS', {k:info[k] for k in ['width','height','duration','r_frame_rate','nb_read_frames']},sha(OUT),flush=True)
