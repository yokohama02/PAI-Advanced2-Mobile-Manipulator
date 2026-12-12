"""OP010: three-shape simulation-only continuous mission; no hardware I/O.
Initialize once from ungrasped scene keyframe; no object or robot pose writes during dynamics.
Known destination and simulated odometry, contact and state monitoring.
"""
import ast, csv, datetime as dt, hashlib, json, math, os, shutil, stat, sys, uuid
from pathlib import Path
import xml.etree.ElementTree as ET

ROOT_NAME='PAI_MobileManipulation_2026_20261129_160746_b0974b'
OP4='OP004_20261129_162551_f03243'
OP5='OP005_20261129_162951_8288aa'
H2='e4615528c7f1e7fe38498843434b85be56d7969b8e66a6370af50b09fbc45c60'
H3='10b4252f611894bf5f4c1e016bd2a10e592e246b76cd238a36d355a5946a2cdb'
H5='6d350794b37b210b38040d00886f83f6780a5f4ab33828064ff431d3f23c758a'
LABELS=('cube','cylinder','sphere')
WHEELS=('fl','fr','rl','rr')
ARM=tuple('actuator'+str(i) for i in range(1,9))
JOINTS=tuple('joint'+str(i) for i in range(1,8))+('finger_joint1','finger_joint2')

def require(ok,msg):
    if not ok: raise RuntimeError(msg)

# OP011-C: reconcile the two observed type-specific Windows attribute discrepancies.
# Keep all non-ambiguous offline/reparse/recall checks fail-closed.
ATTR_AMBIGUOUS=0x40000
ATTR_DIRECTORY_EXTRA=0x10000000
ATTR_BLOCKED=0x441400
ATTR_UNAMBIGUOUS_BLOCKED=0x401400

def attribute_gate(mode,attrs,tag,direct,drive):
    regular=stat.S_ISREG(mode); directory=stat.S_ISDIR(mode)
    if not (regular or directory) or stat.S_ISLNK(mode) or tag!=0 or attrs & ATTR_UNAMBIGUOUS_BLOCKED:
        return False
    if drive!=3 or direct==0xffffffff or direct & ATTR_BLOCKED:
        return False
    if bool(direct & 0x10)!=directory or bool(attrs & 0x10)!=directory:
        return False
    # Reject the directory-only extra bit if Win32 itself reports it.
    if direct & ATTR_DIRECTORY_EXTRA:
        return False
    # Accept only identical attributes or a single observed type-specific extra bit.
    return (attrs==direct or (regular and attrs==(direct | ATTR_AMBIGUOUS))
            or (directory and attrs==(direct | ATTR_DIRECTORY_EXTRA)))

_WINDOWS_API=None
_ATTRIBUTE_RECONCILED=set()

def direct_attributes(path):
    global _WINDOWS_API
    require(os.name=='nt','Windows local path verification required')
    if _WINDOWS_API is None:
        import ctypes
        from ctypes import wintypes
        kernel=ctypes.WinDLL('kernel32',use_last_error=True)
        get=kernel.GetFileAttributesW; get.argtypes=[wintypes.LPCWSTR]; get.restype=wintypes.DWORD
        drive=kernel.GetDriveTypeW; drive.argtypes=[wintypes.LPCWSTR]; drive.restype=wintypes.UINT
        _WINDOWS_API=(get,drive)
    get,drive=_WINDOWS_API
    return int(get(str(path))),int(drive(path.anchor))

def local(p):
    p=Path(p).absolute()
    for a in (p,*p.parents):
        s=a.lstat(); attrs=getattr(s,'st_file_attributes',0); tag=getattr(s,'st_reparse_tag',0)
        direct,drive=direct_attributes(a)
        require(attribute_gate(s.st_mode,attrs,tag,direct,drive),'Unverified project path: '+str(a)+' LSTAT='+hex(attrs)+' WIN32='+hex(direct)+' TAG='+hex(tag)+' DRIVE='+str(drive))
        if attrs!=direct and str(a) not in _ATTRIBUTE_RECONCILED:
            _ATTRIBUTE_RECONCILED.add(str(a))
            print('ATTRIBUTE_RECONCILED:',a,'LSTAT:',hex(attrs),'WIN32:',hex(direct),flush=True)
    return p

def attribute_selftest():
    f=stat.S_IFREG; d=stat.S_IFDIR; l=stat.S_IFLNK
    cases=[(f,0x20,0,0x20,3,True),(f,0x40020,0,0x20,3,True),(d,0x10,0,0x10,3,True),
           (f,0x40020,0,0x40020,3,False),(f,0x40020,0,0x21,3,False),
           (f,0x420,0,0x20,3,False),(f,0x1020,0,0x20,3,False),(f,0x400020,0,0x20,3,False),
           (f,0x20,1,0x20,3,False),(l,0x20,0,0x20,3,False),(f,0x20,0,0x20,4,False),
           (f,0x20,0,0xffffffff,3,False),(f,0x20,0,0x420,3,False),(f,0x20,0,0x10,3,False),
           (d,0x40010,0,0x10,3,False),(f,0x20,0,0x400020,3,False)]
    cases += [(d,0x10000010,0,0x10,3,True),
              (d,0x10000010,0,0x10000010,3,False),
              (f,0x10000020,0,0x20,3,False),
              (d,0x10040010,0,0x10,3,False),
              (d,0x10000410,0,0x10,3,False),
              (d,0x10001010,0,0x10,3,False),
              (d,0x10400010,0,0x10,3,False),
              (d,0x10000010,1,0x10,3,False),
              (d,0x10000010,0,0x10,4,False),
              (d,0x10000010,0,0xffffffff,3,False),
              (d,0x10000010,0,0x20,3,False),
              (d,0x10000011,0,0x10,3,False),
              (d,0x10000010,0,0x410,3,False),
              (d,0x10000010,0,0x40010,3,False),
              (d,0x10000010,0,0x400010,3,False),
              (l,0x10000010,0,0x10,3,False)]
    require(all(attribute_gate(*c[:-1])==c[-1] for c in cases),'Attribute gate selftest failed')
    print('OFFLINE_ATTRIBUTE_GUARDS:',str(len(cases))+'/'+str(len(cases)),'PASS',flush=True)

def output_path_preflight(batch):
    # Exercise new directory, nested directory, newly written file and copied file.
    # Retain these tiny test artifacts as evidence. No existing file is modified.
    probe=local(batch)/'attribute_preflight';probe.mkdir();local(probe)
    nested=probe/'nested';nested.mkdir();local(nested)
    payload=b'OP011-C output path preflight\n'
    src=probe/'probe.bin';dst=nested/'copy.bin'
    with src.open('xb') as f:f.write(payload)
    expected=hashlib.sha256(payload).hexdigest()
    require(sha(src)==expected,'New file preflight hash mismatch')
    with local(src).open('rb') as a, dst.open('xb') as b:shutil.copyfileobj(a,b)
    require(sha(dst)==expected and sha(src)==expected,'Copied file preflight hash mismatch')
    print('OUTPUT_PATH_PREFLIGHT: PASS',flush=True)

def archive_preflight(root):
    import zipfile
    archives={COMMON_ZIP:COMMON_ZIP_SHA,**BASELINE_ZIPS,
        'PAI_MM_OP010_Reproducibility.zip':'b12218304ae774fdb828d7de60c2a949be1579a31ce7621d88e32f0f6d5e74ef',
        R2_ZIP:R2_ZIP_HASH,OP010C_ZIP:OP010C_HASH,
        'PAI_MM_OP011_Controlled_Fault_Tests.zip':'a7f8b0f392c6bcd3c152b7aedc170249909f05a3b3e74cf3f0f2dfb70f47c937',
        'PAI_ThreeRuns_GitHub_READY_83188_20261031.zip':'b062a02e5386a68f7ade64507f516ac223d7488605095dd71c6f128c96b06be0',
        'PAI_OP015_Public_GitHub_Code_And_Models.zip':'bf7aabd472ad89df6250c650ac2597454cde5111bb85e241c60dcd74a4b3c5bb',
        'PAI_OP015_Private_Run_Evidence.zip':'be37825fd1566d0db2ba1c6bec92f4c683af0b7f0acdbff3e646b28c31bdcf86'}
    require(len(archives)==11,'Archive preflight count mismatch')
    for name,h in archives.items():
        path=local(root.parent/name)
        require(path.is_file() and sha(path)==h,'Archive SHA256 mismatch: '+name)
        with zipfile.ZipFile(path) as z:require(z.testzip() is None,'Archive CRC mismatch: '+name)
        require(sha(path)==h,'Archive changed during preflight: '+name)
        print('ARCHIVE_SHA256_CRC: PASS',name,flush=True)
    print('ARCHIVE_PREFLIGHT: 11/11 PASS',flush=True)

def sha(p):
    with local(p).open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()

def inventory(folder,items):
    for n,h in items.items():
        p=Path(n); require(not p.is_absolute() and '..' not in p.parts,'Invalid inventory path')
        require(sha(folder/p)==h,'Hash mismatch: '+str(folder/p))

def eligible(label,confidence,threshold):
    return label=='cube' and math.isfinite(confidence) and threshold<=confidence<=1.


RUN6='OP006A_20261129_170043_9eedbd'
H6='7f7fbbd66dea3019c9e7fcb48978793b680383cdd58048cfade3e3981b403d05'
FEATURE_HASH='ded91a3dfac0a3b08279d626f2d55e873540c5bc43e6eb8104f38a6983af5288'
MODEL_HASH='e465ff2fb771d7a681da0b663467b049a8c14dc80125095ddeb972cb08aac35f'

RUN9B='OP009B_20261129_182339_d54722'
H9B='f41c0faa3b5ab41c9fc32de474943595a41fc44108a21583edc2cdb441d4e66b'
V9B='536fc2d81cf727047bde167ea71f4c365ea39d209ea4c56ea85dffd6431cd3d4'
MAX_CARRY_TILT_DEG=15.
MAX_PLACED_TILT_DEG=5.
BASELINE_ZIPS={
 'PAI_MM_OP009_Continuous_Mission.zip':'e3c57e0fa2d26fe58193f17a7f848b6f0abda25b6ad885bbeb6cf13575c99323',
 'PAI_MM_OP009A_Cylinder_Mission.zip':'00864d697c3cf9cbd983430802367eb7176775e7c46500e3ac48abee5a5e53b0',
 'PAI_MM_OP009B_Sphere_Mission.zip':'4e3512d454ef6b7b4ee156899fa56c9d914e5741df0d7c639eb4e3a45d398dd1'}
RADIUS=.02
ROLLING_FRICTION=.008
MAX_PLACED_SPEED=.01
MAX_PLACED_ANGULAR_SPEED=.1
RUN9A='OP009A_20261129_181453_1cc5f8'
H9A='9b8fafd1507b71e6c0c18a042744da88164e5ed0490bae811902b395f929da77'
V9A='031bf3ca8c01cec683989bcca4f159247081ddfde674d0f8bfed7333c8934270'
RUN9='OP009_20261129_175445_672911'
H9='19d8b24f1d555c850b6d5da74d3709883ce560b25f2b7eb9a04e44bdaa1063ad'
V9='e1964032a8e7ac291b28c1cb5808707bbd97f817833be2360476612a8d007a56'


COMMON_RUN='OP009C_20261129_183325_6c2708'
COMMON_ZIP='PAI_MM_OP009C_Common_Control.zip'
COMMON_ZIP_SHA='9d30d173f4ec0cb8fb91b0bc87e875c90e88a79cc4a360ae9ae1e45830b71d07'
COMMON_EVIDENCE={'OP009C_Summary.json': '41d077d2244668e98de71947c2dac0e0203fdc74f584706bbd6d2ed28765c37f', 'cylinder/OP009C_Report.json': 'f71d5aef3550c201098fc1ee625e2af2f42e9504eeee06954a1a12c2c521ee0e', 'cylinder/OP009C_Candidate.mp4': '031bf3ca8c01cec683989bcca4f159247081ddfde674d0f8bfed7333c8934270', 'sphere/OP009C_Report.json': '7244dfd39a6b71031f3c6a7a69c50d30d2b46760c1aa836dc5278900ae7eeadc', 'sphere/OP009C_Candidate.mp4': '536fc2d81cf727047bde167ea71f4c365ea39d209ea4c56ea85dffd6431cd3d4', 'cube/OP009C_Report.json': 'bd1d8d9e6425fee1cbb1563a6600fb9d5afb87a3e20b8a66d91507346fd6866c', 'cube/OP009C_Candidate.mp4': 'e1964032a8e7ac291b28c1cb5808707bbd97f817833be2360476612a8d007a56'}
# Millimetres and degrees; case 01 exactly reproduces the baseline.
POSITION_CASES=((0,0),(10,0),(-10,0),(0,5),(0,-5),(10,5),(10,-5),(-10,5),(-10,-5),(0,8))
CUBE_YAW=(0,0,0,0,0,5,-5,-5,5,0)

def make_cases():
    return [{'case_id':f'{shape}_{i+1:02d}','shape':shape,'dx_mm':dx,'dy_mm':dy,'yaw_deg':CUBE_YAW[i] if shape=='cube' else 0} for i,(dx,dy) in enumerate(POSITION_CASES) for shape in LABELS]

def common_protected(root):
    require(sha(root.parent/COMMON_ZIP)==COMMON_ZIP_SHA,'OP009C archive changed')
    inventory(root/'outputs'/COMMON_RUN,COMMON_EVIDENCE)

def fixture_selftest():
    cases=make_cases();require(len(cases)==30 and len({c['case_id'] for c in cases})==30,'Case count/identity')
    for shape in LABELS:
        rows=[c for c in cases if c['shape']==shape]
        require(len(rows)==10 and len({(c['dx_mm'],c['dy_mm'],c['yaw_deg']) for c in rows})==10,'Duplicate test conditions')
        require((rows[0]['dx_mm'],rows[0]['dy_mm'],rows[0]['yaw_deg'])==(0,0,0),'Baseline missing')
    require(all(abs(c['dx_mm'])<=10 and abs(c['dy_mm'])<=8 and abs(c['yaw_deg'])<=5 for c in cases),'Case outside proposed envelope')
    print('OFFLINE_FIXTURE_PLAN: 30/30 UNIQUE',flush=True)

def select_profile(label,confidence,threshold):
    require(label in LABELS and math.isfinite(confidence) and threshold==.8 and threshold<=confidence<=1.,'AI profile selection rejected')
    return label

def target_eligible(label,confidence,threshold,selected):
    return selected in LABELS and label==selected and math.isfinite(confidence) and threshold==.8 and threshold<=confidence<=1.

def cylinder_extent(axis_z, radius=RADIUS, half_height=.02):
    require(all(math.isfinite(v) for v in (axis_z,radius,half_height)) and abs(axis_z)<=1.+1e-9 and radius>0 and half_height>0,'Invalid cylinder geometry')
    c=min(1.,abs(axis_z))
    return half_height*c+radius*math.sqrt(max(0.,1.-c*c))

def cylinder_tilt(axis_z):
    require(math.isfinite(axis_z) and abs(axis_z)<=1.+1e-9,'Invalid cylinder orientation')
    return math.degrees(math.acos(max(-1.,min(1.,axis_z))))

def sphere_extent(radius=RADIUS):
    require(math.isfinite(radius) and radius>0,'Invalid sphere radius')
    return radius

def sphere_stable(drift,xy,speed,angular_speed):
    return all(math.isfinite(v) and v>=0 for v in (drift,xy,speed,angular_speed)) and drift<=.005 and xy<=.02 and speed<=MAX_PLACED_SPEED and angular_speed<=MAX_PLACED_ANGULAR_SPEED

def shape_extent(selected,rotation_row,size):
    require(selected in LABELS and len(rotation_row)==3 and len(size)==3,'Unknown geometry')
    require(all(math.isfinite(float(v)) for v in (*rotation_row,*size)),'Invalid geometry')
    if selected=='cube':return sum(abs(float(r))*float(v) for r,v in zip(rotation_row,size))
    if selected=='cylinder':return cylinder_extent(float(rotation_row[2]),float(size[0]),float(size[1]))
    return sphere_extent(float(size[0]))

def dispatch_selftest():
    n=0
    for label in LABELS:
        for c in (.8,1.):
            require(select_profile(label,c,.8)==label,'Dispatch test');n+=1
        for other in LABELS:
            require(target_eligible(other,.9,.8,label)==(other==label),'Class consistency test');n+=1
    for label,c,t in [('unknown',.99,.8),('cube',.799,.8),('sphere',float('nan'),.8),('cylinder',1.01,.8),('cube',.9,.79),('sphere',float('inf'),.8)]:
        try:select_profile(label,c,t)
        except RuntimeError:n+=1
        else:raise RuntimeError('Invalid dispatch accepted')
    q=math.sqrt(.5)
    for label,row,size,expected in [('cube',(0,0,1),(.02,.02,.02),.02),('cube',(q,0,q),(.02,.02,.02),.02*math.sqrt(2)),('cylinder',(0,0,1),(.02,.02,0),.02),('cylinder',(q,0,q),(.02,.02,0),.02*math.sqrt(2)),('sphere',(q,0,q),(.02,0,0),.02)]:
        require(math.isclose(shape_extent(label,row,size),expected),'Extent test');n+=1
    for z,a in [(1,0),(0,90),(-1,180)]:require(math.isclose(cylinder_tilt(z),a),'Tilt test');n+=1
    for values,ok in [((.005,.02,.01,.1),True),((.0051,.01,0,0),False),((0,.021,0,0),False),((0,0,.011,0),False),((0,0,0,.101),False),((float('nan'),0,0,0),False),((0,0,-1,0),False)]:
        require(sphere_stable(*values)==ok,'Rolling stability test');n+=1
    require(n==36,'Unexpected dispatch test count')
    print('OFFLINE_COMMON_DISPATCH: 36/36 PASS',flush=True)

def solve_ik(fk,jac,goal,refrot,seed,lo,hi):
    import numpy as np
    v=seed.copy()
    for _ in range(220):
        p,R=fk(v); ep=goal-p
        er=.5*sum((np.cross(R[:,i],refrot[:,i]) for i in range(3)),np.zeros(3))
        if np.linalg.norm(ep)<.00025 and np.linalg.norm(er)<.002:return v.copy()
        jp,jr=jac(p);J=np.vstack((jp,.35*jr));e=np.r_[ep,.35*er]
        dq=J.T@np.linalg.solve(J@J.T+.003**2*np.eye(6),e)
        v=np.clip(v+np.clip(dq,-.08,.08),lo,hi)
    raise RuntimeError('IK did not converge')


RUN7='OP007_20261129_171346_a039d3'
H7='4282649eb8bb504199bbeafcabb47b0768cccd8b00efec8317ff710f4e4cb4a0'
FAILED_RUN='OP008_20261129_172549_d2943d'
FAILED_HASH='3632df7ec3c5c7de2ca219ac091cb08215eb86f632f93a7515ba3be53cf83191'
FAILED_A_RUN='OP008A_20261129_173423_1b365a'
PLACE_CLEARANCE=.008
MIN_LOWER_GAP=.001
MAX_RELEASE_GAP=.012
NOSLIP_ITERATIONS=10
QUALIFY_SECONDS=30.0
DISTANCE=1.12
DEST_X=-0.894
DEST_Y=0.555

def guard(w,arm_change,grip,stopped,held,fault):
    if fault or not all(math.isfinite(x) for x in (w,grip)) or not -.5<=w<=0 or not 0<=grip<=255:return False
    if w!=0:return not arm_change and grip==0 and held
    return stopped if arm_change or grip!=0 else True

def placement_goal(target, extent, object_offset):
    import numpy as np
    require(np.isfinite(target).all() and np.isfinite(object_offset).all() and .019<=extent<=.035,'Invalid placement geometry')
    return np.asarray(target)+np.array([0.,0.,extent+PLACE_CLEARANCE])-object_offset

def release_gap_ok(gap,xy):
    return math.isfinite(gap) and math.isfinite(xy) and MIN_LOWER_GAP<=gap<=MAX_RELEASE_GAP and 0<=xy<=.015

def placement_selftest():
    import numpy as np
    target=np.array([1.,2.,.732]);offset=np.array([.003,-.002,-.005])
    for extent in (.02,.025,.034):
        goal=placement_goal(target,extent,offset)
        require(np.allclose(goal+offset,target+[0,0,extent+PLACE_CLEARANCE]),'Placement offset test')
    cases=[(.008,.005,True),(.001,.015,True),(.012,0,True),(.0009,0,False),(-.008,0,False),(.0121,0,False),(.008,.0151,False),(float('nan'),0,False)]
    require(all(release_gap_ok(g,xy)==ok for g,xy,ok in cases),'Release gap test')
    print('OFFLINE_PLACEMENT_GEOMETRY: 11/11 PASS',flush=True)

def selftest():
    cases=[((-.5,False,0,False,True,False),True),((-.5,True,0,True,True,False),False),((-.5,False,255,True,True,False),False),((-.5,False,0,True,False,False),False),((-.5,False,0,True,True,True),False),((0,True,0,False,True,False),False),((0,True,0,True,True,False),True),((0,False,255,False,True,False),False),((0,False,255,True,True,False),True),((float('nan'),False,0,True,True,False),False),((-.51,False,0,True,True,False),False),((.1,False,0,True,True,False),False)]
    require(all(guard(*c)==v for c,v in cases),'Transport guard test failed')
    print('OFFLINE_TRANSPORT_GUARDS: 12/12 PASS',flush=True)

def wheel_command(remaining,elapsed):
    require(math.isfinite(remaining) and math.isfinite(elapsed) and 0<=elapsed<=60,'Transport timeout or invalid odometry')
    if remaining<=.002:return 0.
    return -min(.5,max(.07,remaining*4),max(.07,elapsed*.25))

def command(error_x,error_y,valid,elapsed):
    if not valid or not all(math.isfinite(x) for x in (error_x,error_y,elapsed)) or abs(error_y)>.035 or elapsed>12 or error_x<-.035: return None
    if error_x<=.012: return 0.
    return min(.5,max(.09,5*error_x),.10+.8*elapsed)

def approach_selftest():
    assert command(.1,0,True,1)==.5
    assert command(.009,0,True,1)==0
    assert command(.1,.1,True,1) is None
    assert command(.1,0,False,1) is None
    assert command(float('nan'),0,True,1) is None
    assert command(.1,0,True,13) is None
    assert command(-.05,0,True,1) is None
    assert not eligible('sphere',.999,.8) and not eligible('cube',.79,.8)
    print('OFFLINE_GUARDS: 8/8 PASS',flush=True)

def grasp_guard(w,stopped,ai,fault):
    return math.isfinite(w) and w==0. and stopped and ai and not fault

def selftest_grasp():
    cases=[(0.,True,True,False,True),(.1,True,True,False,False),
           (-.1,True,True,False,False),(0.,False,True,False,False),
           (0.,True,False,False,False),(0.,True,True,True,False),
           (float('nan'),True,True,False,False),(float('inf'),True,True,False,False)]
    require(all(grasp_guard(*c[:4])==c[4] for c in cases),'Guard self-test failed')
    print('OFFLINE_GRASP_GUARDS: 8/8 PASS',flush=True)

def retention_gate(samples,dt):
    import numpy as np
    h=np.asarray(samples,dtype=float)
    require(h.ndim==2 and h.shape[1]==4 and len(h)*dt>=3.-1e-9 and np.isfinite(h).all(),'Invalid hold evidence')
    metrics={'lift_min_m':float(h[:,0].min()),'hold_duration_s':len(h)*dt,
        'height_drift_m':float(np.ptp(h[:,0])),'bilateral_fraction':float(np.mean(np.min(h[:,1:3],axis=1)>.02)),
        'max_center_error_m':float(h[:,3].max())}
    require(metrics['lift_min_m']>=.05 and metrics['height_drift_m']<=.008 and metrics['bilateral_fraction']>=.9 and metrics['max_center_error_m']<=.025,'Lift/retention gate failed')
    return metrics


DIAG_HASH='99c512e4292d97e6734fbb9499629ec35b835810a3e36deb64c9fb7d2cc4e057'
DIAG_REPORT_HASH='5625bf5bf68d3c806f2bca7822dc74e405020b061c90e1490f82a779b8d56b3b'
R2_RUN='OP010B_20261129_201707_f869e7'
R2_HASH='64a1d4167519f8abcae580047da8e0b6c7e5077dcdf6e04798567f30875503d2'
R2_ZIP='PAI_MM_OP010B_AI_Robustness.zip'
R2_ZIP_HASH='124593450a07c42cb383bb82096fcfd0ab82089039fd964952f9da0d8ba12f48'

def qualified_r2(root):
    run=local(root/'outputs'/R2_RUN)
    summary=run/'OP010B_Summary.json'; rp=run/'sphere_04'/'OP010_Report.json'
    work=run/'ai_adaptation'; ev=work/'OP010B_AI_Evaluation.json'; model=work/'mm_threeclass_svm_r2.joblib'
    paths=[summary,rp,ev,model,work/'Dataset_Manifest.json',work/'Training_and_Holdout.npz',root.parent/R2_ZIP]
    hashes={str(p):sha(p) for p in paths}
    require(hashes[str(model)]==R2_HASH and hashes[str(root.parent/R2_ZIP)]==R2_ZIP_HASH,'R2 model or OP010B archive hash mismatch')
    s=json.loads(summary.read_text(encoding='utf-8')); r=json.loads(rp.read_text(encoding='utf-8')); e=json.loads(ev.read_text(encoding='utf-8'))
    case=next(c for c in make_cases() if c['case_id']=='sphere_04')
    require(s['operation']=='OP010B' and s['status']=='PASS_AI_ADAPTATION_AND_REGRESSION' and s['case']==case and s['report_sha256']==hashes[str(rp)] and s['model_sha256']==R2_HASH,'OP010B summary mismatch')
    require(r['status']=='PASS_CONTINUOUS_MISSION' and r['model_sha256']==R2_HASH and r['candidate_model_sha256']==R2_HASH and r['minimum_live_confidence']>=.8 and r['final_wheel_commands']==[0.,0.,0.,0.],'R2 regression evidence failed')
    validate_case(r,case)
    require(e['status']=='PASS' and e['training_count']==750 and e['test_count']==576 and e['train_holdout_feature_overlap']==0 and e['zero_or_clipped_rejection']==2 and e['physics_steps']==0,'R2 evaluation gate failed')
    require(len(e['rows'])==576 and len(e['regression'])==10,'R2 evaluation count mismatch')
    for label in LABELS:
        rows=[v for v in e['rows'] if v['expected']==label]; metric=e['class_metrics'][label]
        require(len(rows)==192 and metric['count']==metric['correct']==metric['eligible']==192 and metric['min_confidence']>=.8,'R2 class metrics failed')
        require(all(v['eligible'] and target_eligible(v['prediction'],v['confidence'],.8,label) for v in rows),'R2 heldout inference failed')
    require(all(v['expected']=='sphere' and v['eligible'] and target_eligible(v['prediction'],v['confidence'],.8,'sphere') for v in e['regression']),'R2 diagnostic replay failed')
    return model,hashes

def recheck_r2(hashes):
    for p,h in hashes.items():require(sha(Path(p))==h,'R2 qualification evidence changed: '+p)

def main(root, fixture, batch, case, qualified, fault_spec):
    require(os.name=='nt' and sys.version_info[:3]==(3,13,2),'Expected Windows Python 3.13.2')
    root=local(root);require(root.name==ROOT_NAME,'Unexpected project root')
    out=local(batch)/fault_spec['id'];out.mkdir(); selected=None; selection_verified=False
    report={'operation':'OP010','fixture_shape':fixture,'target_shape':None,'dispatch_source':'LIVE_RGB_SVM','status':'BLOCKED','steps':0,'hardware_interface_used':False,'training_executed':False,'physical_isolation':'USER_CONFIRMED_NOT_INDEPENDENTLY_VERIFIED','initialization':'MM_PICK_HOME_ONCE_CONTINUOUS_RUN','object_pose_written_during_motion':False,'fault_latched':False,'phases':{},'source_integrity':'NOT_TESTED'}
    report['test_case']=dict(case);report['fault_spec']=dict(fault_spec);report['injection']=None;report['brake_test']={'status':'NOT_RUN'}
    d=None;wheels=[];protected=None;video=None;phase='PREFLIGHT';candidate_path=None;candidate_hash=None
    r2_path,r2_hashes=qualified
    brake_check=None; brake_steps=0
    def inject(kind, value):
        require(report['injection'] is None and kind==fault_spec['kind'],'Unexpected repeated injection')
        report['injection']={'kind':kind,'phase':phase,'step':report['steps'],'time_s':float(d.time),'value':value,'wheel_commands':d.ctrl[wheels].tolist()}
        print('FAULT_INJECTED:',json.dumps(report['injection']),flush=True)
    try:
        r2=root/'logs'/'OP002_Report.json';r3=root/'logs'/'OP003_Report_20261129_161629_90d2e6.json';r5=root/'outputs'/OP5/'OP005_Report.json';r4=root/'outputs'/OP4/'OP004_Report.json';prev=root/'outputs'/RUN6;r6=prev/'OP006A_Report.json'
        r7=root/'outputs'/RUN7/'OP007_Report.json'
        failed=root/'outputs'/FAILED_RUN/'OP008_Report.json'
        require(sha(failed)==FAILED_HASH,'Failed-run evidence mismatch')
        failure=json.loads(failed.read_text(encoding='utf-8'));require(failure['status']=='BLOCKED' and failure['failed_phase']=='REVERSE_TRANSPORT' and failure['post_failure_steps']==0,'Unexpected previous failure')
        failed_a=root/'outputs'/FAILED_A_RUN/'OP008A_Report.json';failed_a_hash=sha(failed_a);fa=json.loads(failed_a.read_text(encoding='utf-8'))
        require(fa['operation']=='OP008A' and fa['status']=='BLOCKED' and fa['failed_phase']=='LOWER' and 'Unexpected destination contact' in fa['error'] and fa['post_failure_steps']==0 and fa['source_integrity']=='PASS','Unexpected OP008A evidence')
        require(fa['long_hold']['status']=='PASS' and fa['long_hold']['max_height_change_m']<=.002 and fa['transport']['distance_m']>=1. and fa['transport']['final_speed_mps']<=.01,'Prior transport evidence failed')
        report['op008a_report_sha256_at_preflight']=failed_a_hash
        for p,h in [(r2,H2),(r3,H3),(r5,H5),(r6,H6),(r7,H7)]:require(sha(p)==h,'Prior report hash mismatch: '+p.name)
        prep=json.loads(r2.read_text(encoding='utf-8'));a3=json.loads(r3.read_text(encoding='utf-8'));a5=json.loads(r5.read_text(encoding='utf-8'));a4=json.loads(r4.read_text(encoding='utf-8'));a6=json.loads(r6.read_text(encoding='utf-8'))
        require(a3['status']=='PASS_OFFLINE_REUSE' and a5['status']=='PASS_SIMULATION_MOTION' and a4['status']=='PASS_STATIC_MODEL' and a6['status']=='PASS_AI_APPROACH' and not a6['fault_latched'] and a6['source_integrity']=='PASS','Prior gate failed')
        require(sha(r4)==a5['op004_report_sha256'] and Path(sys.executable)==Path(prep['python_executable']),'Prior report or Python mismatch')
        e=a6['evaluation'];require(e['count']==60 and e['accuracy']>=.95 and min(e['recall'].values())>=.95 and e['false_transport']==0 and e['cube_eligible']>=19 and e['train_test_raw_pixel_overlap']==0 and a6['no_object_rejected'],'AI evaluation gate failed')
        a=a6['approach'];require(a['prediction']=='cube' and a['confidence']>=.8 and a['final_speed_mps']<=.01,'Prior stop gate failed')
        folder=local(prev/'cube'/'scene_copy');scene=folder/'scene.xml';require(Path(a['scene'])==scene,'Scene path mismatch')
        original=prep['panda_asset_inventory'];inv=dict(original);inv.update({'scene.xml':a['scene_sha256'],'panda.xml':a['panda_xml_sha256']})
        model=prev/'mm_threeclass_svm_r1.joblib';source=root/'baseline'/'ai_hand'/'project_code'/'stage5'/'code'/'stage5_ai_camera_v2.py'
        require(a6['training']['model_sha256']==MODEL_HASH and Path(a6['training']['model'])==model,'Model reference mismatch')
        r8=root/'outputs'/'OP008B_20261129_174118_d42dfb'/'OP008B_Report.json'
        h8='62545007a487feaeba13f4df217b24a44889a705c9f8fbf925cabf12c5549204'
        require(sha(r8)==h8,'OP008B evidence hash mismatch')
        a8=json.loads(r8.read_text(encoding='utf-8'))
        require(a8['status']=='PASS_TRANSPORT_PLACEMENT' and a8['source_integrity']=='PASS' and not a8['fault_latched'] and a8['placement']['xy_error_m']<=.02 and a8['placement']['supported'] and a8['transport']['distance_m']>=1.,'Prior placement gate failed')
        r9=root/'outputs'/RUN9/'OP009_Report.json';v9=r9.parent/'OP009_Candidate.mp4'
        require(sha(r9)==H9 and sha(v9)==V9,'OP009 cube baseline evidence hash mismatch')
        a9=json.loads(r9.read_text(encoding='utf-8'))
        require(a9['status']=='PASS_CONTINUOUS_MISSION' and a9['source_integrity']=='PASS' and a9['continuous_clock_verified'] and not a9['fault_latched'] and not a9['object_pose_written_during_motion'] and a9['video']['sha256']==V9 and a9['scene_sha256']==a8['scene_sha256'],'Cube continuous baseline not approved')
        cube_folder=local(r9.parent/'scene_copy');cube_inv=dict(inv);cube_inv.update({'scene.xml':a9['scene_sha256'],'panda.xml':a9['solver']['panda_xml_sha256']})
        r9a=root/'outputs'/RUN9A/'OP009A_Report.json';v9a=r9a.parent/'OP009A_Candidate.mp4'
        require(sha(r9a)==H9A and sha(v9a)==V9A,'OP009A cylinder baseline evidence hash mismatch')
        a9a=json.loads(r9a.read_text(encoding='utf-8'))
        require(a9a['status']=='PASS_CONTINUOUS_MISSION' and a9a['target_shape']=='cylinder' and a9a['source_integrity']=='PASS' and a9a['continuous_clock_verified'] and not a9a['fault_latched'] and not a9a['object_pose_written_during_motion'] and a9a['video']['sha256']==V9A and a9a['cylinder_upright']['status']=='PASS' and a9a['placement']['supported'],'Cylinder continuous baseline not approved')
        cylinder_folder=local(r9a.parent/'scene_copy');cylinder_inv=dict(inv);cylinder_inv.update({'scene.xml':a9a['scene_sha256'],'panda.xml':a9a['solver']['panda_xml_sha256']})
        report['op009a_cylinder_report_sha256']=H9A;report['op009a_cylinder_video_sha256']=V9A
        r9b=root/'outputs'/RUN9B/'OP009B_Report.json';v9b=r9b.parent/'OP009B_Candidate.mp4'
        require(sha(r9b)==H9B and sha(v9b)==V9B,'OP009B sphere baseline evidence hash mismatch')
        a9b=json.loads(r9b.read_text(encoding='utf-8'))
        require(a9b['status']=='PASS_CONTINUOUS_MISSION' and a9b['target_shape']=='sphere' and a9b['source_integrity']=='PASS' and a9b['continuous_clock_verified'] and not a9b['fault_latched'] and not a9b['object_pose_written_during_motion'] and a9b['sphere_stability']['status']=='PASS' and a9b['placement']['supported'],'Sphere continuous baseline not approved')
        sphere_folder=local(r9b.parent/'scene_copy');sphere_inv=dict(inv);sphere_inv.update({'scene.xml':a9b['scene_sha256'],'panda.xml':a9b['solver']['panda_xml_sha256']})
        report['op009b_sphere_report_sha256']=H9B;report['op009b_sphere_video_sha256']=V9B
        report['prior_evaluation']={}
        for label in LABELS:
            cr=[x for x in e['rows'] if x['expected']==label]
            require(len(cr)==20 and sum(x['prediction']==label for x in cr)>=19,'Prior class recall gate failed')
            report['prior_evaluation'][label]={'correct':sum(x['prediction']==label for x in cr),'confidence_eligible':sum(target_eligible(x['prediction'],x['confidence'],.8,label) for x in cr),'count':len(cr),'minimum_confidence':min(x['confidence'] for x in cr)}
        report['op009_cube_report_sha256']=H9;report['op009_cube_video_sha256']=V9
        def protected():
            common_protected(root)
            recheck_r2(r2_hashes)
            require(sha(root.parent/'PAI_MM_OP010_Reproducibility.zip')=='b12218304ae774fdb828d7de60c2a949be1579a31ce7621d88e32f0f6d5e74ef','OP010 source archive changed')
            diag=root/'outputs'/'OP010A_20261129_200255_b061fd'
            require(sha(diag/'OP010A_Diagnostic.json')==DIAG_HASH and sha(diag/'sphere_04'/'OP010_Report.json')==DIAG_REPORT_HASH,'Diagnostic evidence changed')
            for row in json.loads((diag/'OP010A_Diagnostic.json').read_text(encoding='utf-8'))['observations']:
                for kind in ('raw','crop'):
                    require(sha(diag/'sphere_04'/(row['stem']+'_'+kind+'.png'))==row[kind+'_sha256'],'Diagnostic image changed')
            if candidate_path is not None:require(sha(candidate_path)==candidate_hash,'Candidate model changed')
            require(sha(r9b)==H9B and sha(v9b)==V9B,'OP009B sphere baseline evidence changed');inventory(sphere_folder,sphere_inv)
            for name,h in BASELINE_ZIPS.items():require(sha(root.parent/name)==h,'Successful source archive changed: '+name)
            require(sha(r9)==H9 and sha(v9)==V9,'OP009 cube baseline evidence changed');inventory(cube_folder,cube_inv)
            require(sha(r9a)==H9A and sha(v9a)==V9A,'OP009A cylinder baseline evidence changed');inventory(cylinder_folder,cylinder_inv)
            require(sha(r8)==h8,'OP008B evidence changed')
            for p,h in [(r2,H2),(r3,H3),(r5,H5),(r4,a5['op004_report_sha256']),(r6,H6),(r7,H7),(failed,FAILED_HASH),(failed_a,failed_a_hash),(model,MODEL_HASH),(source,FEATURE_HASH)]:require(sha(p)==h,'Protected file changed: '+str(p))
            inventory(folder,inv);inventory(root/'outputs'/OP4/'scene_copy',a4['model_inventory']);inventory(root/'assets'/'mujoco_menagerie'/'franka_emika_panda',original)
            for n,k in [('PAI_ThreeRuns_GitHub_READY_83188_20261031.zip','mobile_robot'),('PAI_OP015_Public_GitHub_Code_And_Models.zip','ai_hand'),('PAI_OP015_Private_Run_Evidence.zip','private_evidence')]:
                h=prep['archive_checks'][k]['sha256'];require(sha(root/'baseline'/'archives'/n)==h and sha(root.parent/n)==h,'Archive changed: '+n)
            for k in ('mobile_robot','ai_hand'):inventory(root/'baseline'/k,prep['archive_checks'][k]['extracted_inventory'])
            require(sha(Path(sys.executable).parent.parent/'pyvenv.cfg')==prep['venv_config_sha256'],'Shared Python config changed')
        a7=json.loads(r7.read_text(encoding='utf-8'));ret=a7['retention']
        require(a7['status']=='PASS_PHYSICAL_GRASP_LIFT' and not a7['fault_latched'] and a7['source_integrity']=='PASS' and not a7['object_pose_written_during_motion'] and a7['op006a_report_sha256']==H6 and a7['model_sha256']==MODEL_HASH and a7['scene_sha256']==a['scene_sha256'] and Path(a7['scene'])==scene,'Prior grasp gate failed')
        require(eligible(a7['stopped_ai']['prediction'],a7['stopped_ai']['confidence'],.8) and ret['lift_min_m']>=.05 and ret['hold_duration_s']>=3 and ret['bilateral_fraction']>=.9 and ret['height_drift_m']<=.008,'Prior retention gate failed')
        protected();print('PROTECTED_INPUTS: PASS',flush=True);approach_selftest();selftest_grasp();selftest()
        import numpy as np
        placement_selftest();dispatch_selftest()
        print('HISTORICAL_CLASS_EVALUATION:',json.dumps(report['prior_evaluation']),flush=True)
        print('ALL_THREE_BASELINES_PROTECTED: PASS',flush=True)
        import mujoco as mj
        from PIL import Image
        import joblib
        from scipy.ndimage import label as cc_label
        from sklearn.pipeline import Pipeline
        from sklearn.preprocessing import StandardScaler
        from sklearn.svm import SVC
        import imageio.v2 as imageio
        require(mj.__version__=='3.14.0','Wrong MuJoCo version')
        # Test fixture setup only. The controller selects its profile from live RGB inference below.
        fixture_folder,fixture_inv={'cube':(cube_folder,cube_inv),'cylinder':(cylinder_folder,cylinder_inv),'sphere':(sphere_folder,sphere_inv)}[fixture]
        new=out/'scene_copy';new.mkdir()
        for n,h in fixture_inv.items():
            dest=new/n;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(local(fixture_folder/n),dest);require(sha(dest)==h,'Asset copy mismatch')
        top=float(a6['design']['table_top_m']);target=np.array([DEST_X,DEST_Y,top])
        for n in ('scene.xml','panda.xml'):
            for el in ET.parse(new/n).iter():
                require(el.tag not in ('plugin','extension'),'Plugin prohibited')
                if el.tag=='include':require(n=='scene.xml' and el.get('file')=='panda.xml','Unexpected include')
                elif 'file' in el.attrib:
                    p=Path(el.get('file'));require(not p.is_absolute() and '..' not in p.parts,'Unsafe asset path')
        inventory(new,fixture_inv);print('FIXTURE_SCENE_INTEGRITY: PASS',flush=True)
        m0=mj.MjModel.from_xml_path(str(scene));m=mj.MjModel.from_xml_path(str(new/'scene.xml'));d=mj.MjData(m)
        require(int(m.opt.noslip_iterations)==NOSLIP_ITERATIONS and int(m0.opt.noslip_iterations)<NOSLIP_ITERATIONS,'NoSlip configuration not applied or no improvement')
        report['solver']={'original_noslip_iterations':int(m0.opt.noslip_iterations),'new_noslip_iterations':int(m.opt.noslip_iterations),'noslip_tolerance':float(m.opt.noslip_tolerance),'cone':int(m.opt.cone),'impratio':float(m.opt.impratio),'panda_xml_sha256':sha(new/'panda.xml')}
        print('NOSLIP_CONFIGURATION:',json.dumps(report['solver']),flush=True)
        require((m.nq,m.nv,m.nu)==(27,25,12) and m.neq==m0.neq and m.ngeom==m0.ngeom+1,'Unexpected scene dimensions')
        for j in range(m.njnt):
            n=m.joint(j).name;k=m0.joint(n).id;require(m.jnt_qposadr[j]==m0.jnt_qposadr[k] and m.jnt_dofadr[j]==m0.jnt_dofadr[k] and m.jnt_type[j]==m0.jnt_type[k],'Joint mapping changed')
        for i in range(m.nu):require(m.actuator(i).name==m0.actuator(i).name and np.array_equal(m.actuator_ctrlrange[i],m0.actuator_ctrlrange[i]),'Actuator mapping changed')
        objbody=m.body('mm_object').id;obj=m.geom('mm_object_geom').id;pick=m.geom('mm_pick_table').id;place=m.geom('mm_place_table').id
        oj=m.joint('mm_object_free').id;require(int(m.jnt_type[oj])==int(mj.mjtJoint.mjJNT_FREE) and int(m.jnt_bodyid[oj])==objbody and int(m.body_jntnum[objbody])==1,'Object not free')
        require(all(int(m.eq_obj1id[i])!=objbody and int(m.eq_obj2id[i])!=objbody for i in range(m.neq) if int(m.eq_type[i]) in (int(mj.mjtEq.mjEQ_CONNECT),int(mj.mjtEq.mjEQ_WELD))), 'Object attachment exists')
        wheels=[m.actuator('mm_drive_'+n).id for n in WHEELS];wj=[int(m.jnt_dofadr[m.joint('mm_wheel_joint_'+n).id]) for n in WHEELS];aids=[m.actuator(n).id for n in ARM];jids=[m.joint(n).id for n in JOINTS];qa=[int(m.jnt_qposadr[j]) for j in jids];ja=[int(m.jnt_dofadr[j]) for j in jids]
        base=m.body('mm_base').id;hand=m.body('hand').id;vadr=int(m.jnt_dofadr[m.joint('mm_base_free').id]);dt_s=float(m.opt.timestep);require(.0001<=dt_s<=.01,'Unexpected step size')
        oadr=int(m.jnt_dofadr[oj]);fingers=[m.body(n).id for n in ('left_finger','right_finger')];pads=[]
        for b in fingers:
            gs=[g for g in range(m.ngeom) if m.geom_bodyid[g]==b and m.geom_type[g]==mj.mjtGeom.mjGEOM_BOX and m.geom_contype[g]!=0];require(gs,'Finger pad missing');pads.append(max(gs,key=lambda g:np.prod(m.geom_size[g])))
        tires={m.geom('mm_tire_'+n).id for n in WHEELS};floor={g for g in range(m.ngeom) if m.geom_bodyid[g]==0 and m.geom_type[g]==mj.mjtGeom.mjGEOM_PLANE};require(floor,'Floor missing')
        require(np.allclose(m.actuator_ctrlrange[wheels],[-1,1]) and np.allclose(m.actuator_ctrlrange[aids[-1]],[0,255]) and abs(float(m.body_mass[objbody])-.015)<1e-9,'Unexpected model limits')
        # Initialize once from the original ungrasped scene keyframe; no later state restore.
        mj.mj_resetDataKeyframe(m,d,m.key('mm_pick_home').id)
        # Test fixture initialization ONLY, before any sensing or physics step.
        require(case in make_cases() and case['shape']==fixture and report['steps']==0 and d.time==0.,'Invalid test fixture')
        oq=int(m.jnt_qposadr[oj]);original_pose=d.qpos[oq:oq+7].copy()
        d.qpos[oq]+=case['dx_mm']/1000.;d.qpos[oq+1]+=case['dy_mm']/1000.
        if case['yaw_deg']!=0:
            require(fixture=='cube','Yaw perturbation only for cube')
            a=math.radians(case['yaw_deg'])/2
            rot=np.array([math.cos(a),0.,0.,math.sin(a)])
            q=np.empty(4);mj.mju_mulQuat(q,rot,original_pose[3:7]);d.qpos[oq+3:oq+7]=q
        mj.mj_forward(m,d)
        report['fixture_initialization']={'original_object_qpos':original_pose.tolist(),'applied_object_qpos':d.qpos[oq:oq+7].tolist(),'step':0,'time_s':float(d.time)}
        # Confirm the whole object footprint stays on the pickup table.
        R=d.geom_xmat[pick].reshape(3,3);local_center=R.T@(d.geom_xpos[obj]-d.geom_xpos[pick]);bound=math.sqrt(2.)*.02 if fixture=='cube' else .02
        require(np.all(np.abs(local_center[:2])+bound<=m.geom_size[pick,:2]),'Initial object outside pickup support')
        print('FIXTURE_VARIATION:',json.dumps(case),flush=True)
        require(abs(float(d.time))<1e-12 and np.all(d.ctrl[wheels]==0) and d.ctrl[aids[-1]]==255,'Invalid mission initial state')
        require(any({int(c.geom1),int(c.geom2)}=={obj,pick} for c in d.contact) or abs(d.geom_xpos[obj,2]-top-.02)<.004,'Object not on pickup table at initialization')
        require(abs(float(d.xpos[base,0]))<.01,'Initial base pose unexpected')
        print('FIXTURE_INITIAL_STATE: PASS',flush=True)
        report['initial_state']={'base_xyz_m':d.xpos[base].tolist(),'object_xyz_m':d.xpos[objbody].tolist(),'time_s':float(d.time)}
        report['scene']=str(new/'scene.xml');report['scene_sha256']=sha(new/'scene.xml');report['model_sha256']=MODEL_HASH
        newinv=dict(inv);newinv['scene.xml']=report['scene_sha256'];newinv['panda.xml']=report['solver']['panda_xml_sha256'];inventory(new,newinv)
        # OP010 validates physical behavior; retain all sensor/phase PNG and CSV evidence.
        # Video rendering is disabled for these 30 cases, not for the preserved OP009C baseline.
        report['video']={'status':'NOT_REQUESTED_OP010','reason':'Reproducibility test; phase images and CSV retained'}
        def record_frame(ren,force=False):
            return
        def advance():
            require(not report['fault_latched'] and selection_verified and selected in LABELS,'Unverified AI profile or latched fault; physics prohibited')
            mj.mj_step(m,d);report['steps']+=1;mj.mj_forward(m,d)
        print('CONTINUOUS_INITIALIZATION: PASS',flush=True)
        nodes=[n for n in ast.parse(source.read_bytes()).body if isinstance(n,ast.FunctionDef) and n.name in ('check','features')]
        require(len(nodes)==2 and all(not n.decorator_list for n in nodes),'Feature source unexpected')
        ns={'math':math};exec(compile(ast.Module(body=nodes,type_ignores=[]),str(source),'exec'),ns);features=ns['features']
        require(sha(r2_path)==R2_HASH,'R2 model mismatch before load')
        bundle=joblib.load(r2_path);clf=bundle['pipeline'];threshold=float(bundle['confidence_threshold']);classes=list(map(int,clf.classes_))
        require(tuple(bundle['labels'])==LABELS and bundle['input_kind']=='RGB image pixels' and threshold==.8 and type(clf) is Pipeline and [type(s) for _,s in clf.steps]==[StandardScaler,SVC] and clf.n_features_in_==1672 and classes==[0,1,2] and bundle['training_operation']=='OP010B' and bundle['feature_source_sha256']==FEATURE_HASH,'Unexpected model metadata')
        width,height=640,480
        def capture(m,d,renderer,depth=False):
            renderer.update_scene(d,camera='mm_inspection_camera');rgb=np.asarray(renderer.render()).copy();z=None
            if depth:
                renderer.enable_depth_rendering()
                try:renderer.update_scene(d,camera='mm_inspection_camera');z=np.asarray(renderer.render()).copy()
                finally:renderer.disable_depth_rendering()
            return rgb,z
        def segment(rgb):
            a=rgb.astype(np.float32);r,g,b=a.transpose(2,0,1);mask=(r>70)&(r>1.30*g)&(r>1.18*b)&(r-g>30)
            lab,n=cc_label(mask,np.ones((3,3),int));counts=np.bincount(lab.ravel());ids=[i for i in range(1,len(counts)) if counts[i]>=100]
            require(len(ids)==1,'No unique red object candidate')
            ys,xs=np.where(lab==ids[0]);x0,x1=xs.min(),xs.max()+1;y0,y1=ys.min(),ys.max()+1
            side=int(4*max(x1-x0,y1-y0));cx=(x0+x1)/2;cy=(y0+y1)/2;left=int(round(cx-side/2));upper=int(round(cy-side/2))
            require(side>=48 and x0>1 and y0>1 and x1<width-1 and y1<height-1,'Candidate clipped or too small')
            # Padding retains a fixed normalized scale, never inserts a shape or class label.
            crop=Image.fromarray(rgb).crop((left,upper,left+side,upper+side)).resize((256,256),Image.Resampling.BILINEAR)
            return crop,ys,xs
        phase='R2_QUALIFIED_MODEL_LOAD'
        candidate_path=r2_path;candidate_hash=R2_HASH
        report['offline_training_executed']=False;report['candidate_training_operation']='OP010B';report['candidate_model_sha256']=candidate_hash;report['model_sha256']=candidate_hash
        protected();require(report['steps']==0 and d.time==0.,'R2 preflight moved mission state')
        print('R2_FIXED_MODEL: PASS',candidate_hash,flush=True)
        def infer(rgb):
            crop,ys,xs=segment(rgb);x=features(crop);require(x.shape==(1672,) and np.isfinite(x).all(),'Invalid features')
            p=int(clf.predict(x.reshape(1,-1))[0]);pr=clf.predict_proba(x.reshape(1,-1))[0];require(p in classes and len(pr)==3 and np.isfinite(pr).all() and ((pr>=0)&(pr<=1)).all(),'Invalid prediction')
            confidence=float(pr[classes.index(p)])
            report['live_inference_count']=report.get('live_inference_count',0)+1
            report['minimum_live_confidence']=min(report.get('minimum_live_confidence',1.),confidence)
            return LABELS[p],confidence,crop,ys,xs
        phase='AI_PROFILE_SELECTION'
        with mj.Renderer(m,height=height,width=width) as ren:
            rgb,_=capture(m,d,ren)
            if fault_spec['kind']=='no_object':
                inject('no_object','BLACK_RGB_FRAME');rgb=np.zeros_like(rgb)
            p,c,crop,_,_=infer(rgb)
            if fault_spec['kind']=='initial_low':
                inject('initial_low',.79);c=.79
            elif fault_spec['kind']=='unknown':
                inject('unknown','unknown');p='unknown'
            report['dispatch_prediction']={'prediction':p,'confidence':c,'time_s':float(d.time),'steps':report['steps']}
            Image.fromarray(rgb).save(out/'Dispatch_Camera.png');crop.save(out/'Dispatch_AI.png')
        selected=select_profile(p,c,threshold)
        report['target_shape']=selected
        report['selected_profile']={'cube':'CUBE_BOX_EXTENT_RGBD','cylinder':'CYLINDER_AXIS_EXTENT_UPRIGHT','sphere':'SPHERE_RADIUS_ROLLING'}[selected]
        print('AI_PROFILE_SELECTED:',json.dumps(report['dispatch_prediction']),report['selected_profile'],flush=True)
        # Independent test oracle may only veto, never choose the control profile.
        require(selected==fixture,'AI prediction differs from test truth; motion blocked')
        expected_type={'cube':mj.mjtGeom.mjGEOM_BOX,'cylinder':mj.mjtGeom.mjGEOM_CYLINDER,'sphere':mj.mjtGeom.mjGEOM_SPHERE}[selected]
        require(int(m.geom_type[obj])==int(expected_type),'Shape/model mismatch')
        if selected=='cube':require(np.allclose(m.geom_size[obj],[.02,.02,.02]),'Cube dimensions')
        elif selected=='cylinder':
            require(np.allclose(m.geom_size[obj,:2],[.02,.02]) and cylinder_tilt(float(d.geom_xmat[obj].reshape(3,3)[2,2]))<=MAX_PLACED_TILT_DEG,'Cylinder geometry or initial tilt')
        else:require(abs(float(m.geom_size[obj,0])-RADIUS)<1e-9 and int(m.geom_condim[obj])==6 and np.allclose(m.geom_friction[obj],[2.,.015,ROLLING_FRICTION]),'Sphere rolling configuration')
        report['shape_geometry']={'type':selected,'size_m':m.geom_size[obj].tolist(),'mass_kg':float(m.body_mass[objbody]),'condim':int(m.geom_condim[obj]),'friction':m.geom_friction[obj].tolist()}
        selection_verified=True;report['dispatch_oracle']='PASS';print('AI_DISPATCH_GATE: PASS',flush=True)
        def locate(m,d,depth,ys,xs):
            # RGB mask plus metric optical-axis depth. Transform using calibrated camera pose and simulated odometry.
            z=depth[ys,xs];good=np.isfinite(z)&(z>.03)&(z<2.);require(np.count_nonzero(good)>=100,'Invalid depth')
            z=z[good];px=xs[good]+.5;py=ys[good]+.5;f=height/(2*math.tan(math.radians(48)/2));cam=np.column_stack(((px-width/2)*z/f,-(py-height/2)*z/f,-z))
            cid=m.camera('mm_inspection_camera').id;rot=d.cam_xmat[cid].reshape(3,3);center=np.median(cam@rot.T+d.cam_xpos[cid],axis=0)
            # Retain the calibrated visible-surface offset for all three profiles.
            # For cylinder/sphere, infer Z from the known table and nominal dimensions,
            # not the simulator object's actual pose. The independent grasp oracle only vetoes.
            ray=center-d.cam_xpos[cid];ray/=np.linalg.norm(ray);center+=.012*ray
            if selected in ('cylinder','sphere'):center[2]=top+RADIUS
            base=m.body('mm_base').id;return d.xmat[base].reshape(3,3).T@(center-d.xpos[base])
        def approach():
            nonlocal phase,brake_check
            phase='AI_APPROACH'
            wheels=[m.actuator('mm_drive_'+n).id for n in WHEELS];wj=[int(m.jnt_dofadr[m.joint('mm_wheel_joint_'+n).id]) for n in WHEELS];aids=[m.actuator(n).id for n in ARM];home=d.ctrl[aids].copy();b=m.body('mm_base').id;vadr=int(m.jnt_dofadr[m.joint('mm_base_free').id]);timestep=float(m.opt.timestep)
            require(.0001<=timestep<=.01 and np.allclose(m.actuator_ctrlrange[wheels],[-1,1]),'Unexpected model limits')
            table=m.geom('mm_pick_table').id;place=m.geom('mm_place_table').id;obj=m.geom('mm_object_geom').id;tires={m.geom('mm_tire_'+n).id for n in WHEELS};start=d.xpos[b].copy();warnings=np.asarray(d.warning.number).copy()
            def pair(c):return tuple(sorted((int(c.geom1),int(c.geom2))))
            def tire_floor(g,h):return (g in tires and int(m.geom_bodyid[h])==0 and h not in (table,place)) or (h in tires and int(m.geom_bodyid[g])==0 and g not in (table,place))
            prior_contacts={pair(c):float(c.dist) for c in d.contact}
            def speed():return float(np.linalg.norm(d.qvel[vadr:vadr+3]))
            def check():
                require(all(np.isfinite(x).all() for x in (d.qpos,d.qvel,d.qacc,d.ctrl)) and np.array_equal(np.asarray(d.warning.number),warnings),'Invalid state or warning')
                mat=d.xmat[b].reshape(3,3);tilt=math.degrees(math.acos(np.clip(mat[2,2],-1,1)));yaw=abs(math.degrees(math.atan2(mat[1,0],mat[0,0])));require(tilt<=5 and yaw<=8 and speed()<=.14 and np.linalg.norm(d.qvel[vadr+3:vadr+6])<=.6 and max(abs(d.qvel[wj]))<=1.5,'Motion limit exceeded')
                require(abs(float(d.xpos[b,1]-start[1]))<=.035 and -.02<=d.xpos[b,0]-start[0]<=.36 and abs(d.xpos[b,2]-start[2])<=.04,'Workspace limit exceeded')
                for n in JOINTS:
                    j=m.joint(n).id;lo,hi=m.jnt_range[j];tol=.003 if 'finger' in n else .025;require(lo-tol<=d.qpos[int(m.jnt_qposadr[j])]<=hi+tol,'Joint range exceeded: '+n)
                for c in d.contact:
                    g,h=int(c.geom1),int(c.geom2)
                    if {g,h}=={table,obj}:require(c.dist>=-.008,'Object support penetration')
                    elif table in (g,h) or place in (g,h) or obj in (g,h):raise RuntimeError('Unexpected robot/table/object contact')
                    elif tire_floor(g,h):require(c.dist>=-.015,'Tire penetration')
                    else:
                        require(m.geom_bodyid[g]!=0 and m.geom_bodyid[h]!=0,'Non-wheel floor contact')
                        require(c.dist>=min(-.004,prior_contacts.get(pair(c),0)-.003),'Unexpected deep contact')
            def step(w):
                require(math.isfinite(w) and 0<=w<=.5,'Wheel command rejected');check();d.ctrl[aids]=home;d.ctrl[wheels]=w;advance();check();record_frame(ren)
            brake_check=check
            goal=np.asarray(a6['design']['pickup_relative_m'],dtype=float)
            with mj.Renderer(m,height=height,width=width) as ren, (out/'OP010_Approach.csv').open('x',newline='',encoding='utf-8') as f:
                writer=csv.writer(f);writer.writerow(['time_s','prediction','confidence','estimated_x_m','estimated_y_m','wheel_command_rad_s','base_x_m','speed_mps'])
                def observe():
                    rgb,depth=capture(m,d,ren,True);p,c,crop,ys,xs=infer(rgb)
                    if fault_spec['kind'] in ('moving_wrong','moving_low') and report['steps']>=1400 and report['injection'] is None:
                        require(speed()>.02 and abs(float(d.ctrl[wheels[0]]))>0,'Fault trigger not moving')
                        if fault_spec['kind']=='moving_wrong':
                            p=next(label for label in LABELS if label!=selected);c=.99;inject('moving_wrong',{'prediction':p,'confidence':c})
                        else:
                            c=.79;inject('moving_low',{'prediction':p,'confidence':c})
                    report['last_live_ai']={'phase':phase,'prediction':p,'confidence':c,'time_s':float(d.time)};require(target_eligible(p,c,threshold,selected),'Live AI rejected motion: '+json.dumps(report['last_live_ai']));rel=locate(m,d,depth,ys,xs);require(np.isfinite(rel).all(),'Invalid camera position estimate');return rgb,crop,p,c,rel
                rgb,crop,p,c,rel=observe();Image.fromarray(rgb).save(out/'OP010_Initial_Camera.png');crop.save(out/'OP010_Initial_AI.png');require(abs(rel[1]-goal[1])<=.035 and .08<rel[0]-goal[0]<.35,'Initial visual alignment outside envelope')
                print('LIVE_SELECTED_SHAPE_GATE: PASS',selected,flush=True);record_frame(ren,True)
                for _ in range(math.ceil(2/timestep)):step(0.)
                require(speed()<=.01,'Settle failed');begin=float(d.time);done=False
                for i in range(121):
                    rgb,crop,p,c,rel=observe();elapsed=float(d.time)-begin;w=command(float(rel[0]-goal[0]),float(rel[1]-goal[1]),True,elapsed)
                    require(w is not None,'Visual approach guard rejected');writer.writerow([float(d.time),p,c,float(rel[0]),float(rel[1]),w,float(d.xpos[b,0]),speed()]);f.flush()
                    if w==0:done=True;break
                    for _ in range(max(1,round(.10/timestep))):step(w)
                require(done,'Approach timeout')
                for _ in range(math.ceil(1.5/timestep)):step(0.)
                require(speed()<=.01 and np.linalg.norm(d.qvel[vadr+3:vadr+6])<=.05 and max(abs(d.qvel[wj]))<=.15,'Stop failed')
                rgb,crop,p,c,rel=observe();Image.fromarray(rgb).save(out/'OP010_Final_Camera.png');crop.save(out/'OP010_Final_AI.png')
                # Evaluation oracle only, after stopping. Never influences the wheel command.
                actual=d.xmat[b].reshape(3,3).T@(d.xpos[m.body('mm_object').id]-d.xpos[b]);err=actual-goal;dist=float(d.xpos[b,0]-start[0])
                report['approach']={'prediction':p,'confidence':c,'travel_m':dist,'actual_pick_error_m':err.tolist(),'estimated_relative_object_m':rel.tolist(),'final_speed_mps':speed(),'scene':str(new/'scene.xml'),'scene_sha256':sha(new/'scene.xml'),'panda_xml_sha256':sha(new/'panda.xml')}
                cam=mj.MjvCamera();cam.lookat[:]=d.xpos[b]+[.25,0,.4];cam.distance=2.2;cam.azimuth=135;cam.elevation=-25;ren.update_scene(d,camera=cam);Image.fromarray(ren.render()).save(out/'OP010_Final_View.png')
                print(f'APPROACH_TRAVEL_M: {dist:.5f} PICK_ERROR_M: {err.tolist()} FINAL_SPEED_MPS: {speed():.8f}',flush=True)
                require(.12<=dist<=.34 and np.linalg.norm(err[:2])<=.035 and abs(err[2])<=.015,'Stopped outside proposed pickup envelope')
            report['approach_end_time_s']=float(d.time)
            print('AI_APPROACH_AND_STOP: PASS',flush=True)
        def grasp():
            nonlocal phase
            table=pick;timestep=dt_s
            start=d.xpos[base].copy();warnings=np.asarray(d.warning.number).copy();existing={tuple(sorted((int(c.geom1),int(c.geom2)))):float(c.dist) for c in d.contact}
            def stopped(v):return np.linalg.norm(v.qvel[vadr:vadr+3])<=.01 and np.linalg.norm(v.qvel[vadr+3:vadr+6])<=.05 and max(abs(v.qvel[wj]))<=.15
            def center(v):return np.mean(v.geom_xpos[pads],axis=0)
            def forces(v):
                normals=[0.,0.]
                for i,c in enumerate(v.contact):
                    g,h=int(c.geom1),int(c.geom2)
                    if obj not in (g,h):continue
                    b=int(m.geom_bodyid[h if g==obj else g])
                    if b in fingers:
                        force=np.zeros(6);mj.mj_contactForce(m,v,i,force);normals[fingers.index(b)]+=max(0.,float(force[0]))
                return normals
            def contacts(v,allow):
                for c in v.contact:
                    g,h=int(c.geom1),int(c.geom2);p={g,h};b1,b2=int(m.geom_bodyid[g]),int(m.geom_bodyid[h]);dist=float(c.dist)
                    if p=={table,obj}:require(dist>=-.008,'Object support penetration')
                    elif table in p or place in p:raise RuntimeError('Unexpected robot/table contact')
                    elif obj in p:
                        other=b2 if g==obj else b1
                        require(allow and other in fingers and dist>=-.008,'Unexpected object contact')
                    elif (g in tires and h in floor) or (h in tires and g in floor):require(dist>=-.015,'Tire penetration')
                    else:
                        require(b1!=0 and b2!=0,'Non-wheel floor contact')
                        require(dist>=min(-.004,existing.get(tuple(sorted((g,h))),0.)-.003),'Unexpected deep self contact')
            def check(allow):
                require(all(np.isfinite(x).all() for x in (d.qpos,d.qvel,d.qacc,d.ctrl)) and np.array_equal(np.asarray(d.warning.number),warnings),'Invalid state or warning')
                mat=d.xmat[base].reshape(3,3);tilt=math.degrees(math.acos(np.clip(mat[2,2],-1,1)))
                require(tilt<=5 and stopped(d) and np.linalg.norm(d.xpos[base,:2]-start[:2])<=.02 and abs(d.xpos[base,2]-start[2])<=.04,'Base stability or stop interlock failed')
                require(np.all(d.ctrl[wheels]==0) and max(abs(d.qvel[ja[:7]]))<=2.0,'Wheel/arm velocity limit')
                for i,j in enumerate(jids):
                    lo,hi=m.jnt_range[j];tol=.003 if i>=7 else .025;require(lo-tol<=d.qpos[qa[i]]<=hi+tol,'Joint range exceeded: '+JOINTS[i])
                require(abs(d.qpos[qa[-1]]-d.qpos[qa[-2]])<=.008,'Finger asymmetry')
                contacts(d,allow)
            phase='GRASP_AI_GATE'
            ai=False;last_arm=d.ctrl[aids[:7]].copy();last_grip=255.;hold=[]
            def observe(ren,label):
                rgb,depth=capture(m,d,ren,True);p,c,crop,ys,xs=infer(rgb);report['last_live_ai']={'phase':phase,'prediction':p,'confidence':c,'time_s':float(d.time)};require(target_eligible(p,c,threshold,selected),'Live AI rejected grasp: '+json.dumps(report['last_live_ai']));rel=locate(m,d,depth,ys,xs);require(np.isfinite(rel).all(),'Invalid object estimate')
                Image.fromarray(rgb).save(out/(label+'_Camera.png'));crop.save(out/(label+'_AI.png'));return p,c,rel
            # AI gate before any dynamic steps; settle and reobserve before arm descent.
            with mj.Renderer(m,height=height,width=width) as ren,(out/'OP010_Grasp_Motion.csv').open('x',newline='',encoding='utf-8') as f:
                writer=csv.writer(f);writer.writerow(['phase','time_s','object_x','object_y','object_z','grip_x','grip_y','grip_z','left_force_n','right_force_n','base_drift_m','base_speed_mps','grip_command'])
                p,c,rel=observe(ren,'Initial');ai=True;report['initial_ai']={'prediction':p,'confidence':c,'relative_m':rel.tolist()};print('LIVE_SELECTED_SHAPE_GATE: PASS',selected,flush=True)
                lo=np.maximum(m.jnt_range[jids[:7],0],m.actuator_ctrlrange[aids[:7],0])+.01;hi=np.minimum(m.jnt_range[jids[:7],1],m.actuator_ctrlrange[aids[:7],1])-.01
                z0=None
                def step(cmd,g,allow):
                    nonlocal last_arm,last_grip
                    require(grasp_guard(0.,stopped(d),ai,report['fault_latched']),'Arm motion interlock rejected');check(allow)
                    require(np.isfinite(cmd).all() and np.all(cmd>=lo) and np.all(cmd<=hi) and math.isfinite(g) and 0<=g<=255,'Invalid arm/gripper command')
                    d.ctrl[wheels]=0.;d.ctrl[aids[:7]]=cmd;d.ctrl[aids[-1]]=g;last_arm=cmd.copy();last_grip=g
                    advance();check(allow);record_frame(ren)
                    require(np.max(abs(d.qpos[qa[:7]]-cmd))<=.15,'Arm tracking error')
                def run(name,seconds,armfn,gripfn,allow,keep=False):
                    nonlocal phase
                    phase=name;n=math.ceil(seconds/timestep);stride=max(1,round(.05/timestep))
                    for k in range(n):
                        u=(k+1)/n;s=u*u*(3-2*u);cmd=armfn(s);g=float(gripfn(s));step(cmd,g,allow)
                        l,r=forces(d);xyz=d.xpos[objbody].copy();grip=center(d);err=float(np.linalg.norm(xyz-grip))
                        if name in ('LIFT','HOLD_LIFT'):
                            require(err<=.025 and xyz[2]>=z0-.004,'Object slipped or dropped')
                        if keep:hold.append((float(xyz[2]-z0),l,r,err))
                        if k%stride==0 or k==n-1:writer.writerow([name,float(d.time),*xyz,*grip,l,r,float(np.linalg.norm(d.xpos[base,:2]-start[:2])),float(np.linalg.norm(d.qvel[vadr:vadr+3])),g])
                    f.flush();report['phases'][name]={'status':'PASS','object_xyz_m':d.xpos[objbody].tolist(),'finger_force_n':forces(d)}
                    cam=mj.MjvCamera();cam.lookat[:]=d.xpos[base]+[.30,0,.46];cam.distance=1.8;cam.azimuth=135;cam.elevation=-25;ren.update_scene(d,camera=cam);Image.fromarray(ren.render()).save(out/('GRASP_'+name+'.png'))
                    print('PHASE_END:',name,'OBJECT_Z_M:',float(d.xpos[objbody,2]),'FINGER_FORCE_N:',forces(d),flush=True)
                home=d.ctrl[aids[:7]].copy();run('SETTLE',1.,lambda s:home,lambda s:255.,False)
                require(stopped(d),'Settle stop failed');p,c,rel=observe(ren,'Stopped');report['stopped_ai']={'prediction':p,'confidence':c,'relative_m':rel.tolist()}
                # Estimate from RGB-D only. Simulator truth is reserved for independent safety checks.
                goal=d.xpos[base]+d.xmat[base].reshape(3,3)@rel
                z0=float(d.xpos[objbody,2]);require(any({int(c.geom1),int(c.geom2)}=={obj,table} and (selected!='sphere' or int(c.dim)==6) for c in d.contact),'Object not settled with required contact on pickup table')
                refrot=d.xmat[hand].reshape(3,3).copy();start_grip=center(d);require(refrot[2,2]<-.97 and .04<=start_grip[2]-goal[2]<=.12 and np.linalg.norm((goal-start_grip)[:2])<=.035,'Visual grasp target outside envelope')
                qseed=d.qpos[qa[:7]].copy();frozen=d.qpos.copy();kin=mj.MjData(m);kin.qpos[:]=frozen;kin.ctrl[:]=d.ctrl;mj.mj_forward(m,kin)
                # Pad center is fixed in the hand frame at the open symmetric finger pose.
                offset=refrot.T@(start_grip-d.xpos[hand])
                def fk(q):
                    kin.qpos[:]=frozen;kin.qpos[qa[:7]]=q;mj.mj_forward(m,kin);R=kin.xmat[hand].reshape(3,3).copy();return kin.xpos[hand]+R@offset,R
                def jac(point):
                    jp=np.zeros((3,m.nv));jr=np.zeros_like(jp);mj.mj_jac(m,kin,jp,jr,point,hand);return jp[:,ja[:7]],jr[:,ja[:7]]
                path=[qseed.copy()]
                for s in np.linspace(0,1,31)[1:]:path.append(solve_ik(fk,jac,start_grip+s*(goal-start_grip),refrot,path[-1],lo,hi))
                path=np.asarray(path);require(np.max(np.abs(np.diff(path,axis=0)))<=.15,'IK waypoint jump')
                for q in path:
                    fk(q);contacts(kin,False)
                print('IK_AND_OPEN_TRAJECTORY: PASS | WAYPOINTS:',len(path),flush=True)
                report['grasp_target_world_m']=goal.tolist();report['ik_waypoints']=path.tolist()
                def ramp(s,reverse=False):
                    t=(1-s if reverse else s)*(len(path)-1);j=min(int(t),len(path)-2);u=t-j;return path[j]*(1-u)+path[j+1]*u
                run('APPROACH',3.,ramp,lambda s:255.,False)
                run('ALIGN',.7,lambda s:path[-1],lambda s:255.,False)
                # Oracle check cannot select or adjust target; it can only veto motion.
                err=float(np.linalg.norm(d.xpos[objbody]-center(d)));report['alignment_error_m']=err;require(err<=.012,'Independent gripper alignment gate failed')
                print('GRASP_ALIGNMENT: PASS | ERROR_M:',err,flush=True)
                run('CLOSE',2.,lambda s:path[-1],lambda s:255*(1-s),True)
                run('GRASP_HOLD',.6,lambda s:path[-1],lambda s:0.,True)
                require(min(forces(d))>.02,'Bilateral grasp missing; lift blocked');print('BILATERAL_GRASP_CONTACT: PASS',flush=True)
                run('LIFT',3.,lambda s:ramp(s,True),lambda s:0.,True)
                run('HOLD_LIFT',3.,lambda s:path[0],lambda s:0.,True,True)
                report['retention']=retention_gate(hold,timestep);require(min(forces(d))>.02 and stopped(d),'Final retention/stop failed')
                report['base_drift_m']=float(np.linalg.norm(d.xpos[base,:2]-start[:2]));report['object_initial_z_m']=z0;report['grasp_end_time_s']=float(d.time)
                print('LIFT_RETENTION_GATE: PASS',json.dumps(report['retention']),flush=True)
                print('GRASP_STOP: PASS',flush=True)
        approach()
        grasp()
        require(report['grasp_end_time_s']>report['approach_end_time_s']>0.,'Nonmonotonic mission time')
        print('CONTINUOUS_GRASP_AND_LIFT: PASS',flush=True)
        phase='CARRY_START'
        require(np.all(d.ctrl[wheels]==0) and d.ctrl[aids[-1]]==0,'Invalid held control state')
        start=d.xpos[base].copy();z0=float(report['object_initial_z_m']);held_z=float(d.xpos[objbody,2]);home=d.ctrl[aids[:7]].copy();warnings=np.asarray(d.warning.number).copy();existing={tuple(sorted((int(c.geom1),int(c.geom2)))):float(c.dist) for c in d.contact}
        distance_goal=float(start[0]-DEST_X)
        require(1.0<=distance_goal<=1.25 and abs(start[1])<.005 and held_z-z0>=.05,'Destination or initial lift mismatch')
        report['planned_reverse_m']=distance_goal
        report.update(op007_report_sha256=H7,model_sha256=candidate_hash,prior_scene_sha256=a7['scene_sha256'],scene=str(new/'scene.xml'),scene_sha256=sha(new/'scene.xml'),destination_xyz_m=target.tolist(),nominal_reverse_m=DISTANCE)
        require(report['scene_sha256']==newinv['scene.xml'],'Work scene changed');inventory(new,newinv)
        print('AUGMENTED_SCENE_MAPPING: PASS',flush=True)
        def speed():return float(np.linalg.norm(d.qvel[vadr:vadr+3]))
        def stopped():return speed()<=.01 and np.linalg.norm(d.qvel[vadr+3:vadr+6])<=.05 and max(abs(d.qvel[wj]))<=.15
        def center(v):return np.mean(v.geom_xpos[pads],axis=0)
        def forces(v):
            normals=[0.,0.]
            for i,c in enumerate(v.contact):
                g,h=int(c.geom1),int(c.geom2)
                if obj not in (g,h):continue
                b=int(m.geom_bodyid[h if g==obj else g])
                if b in fingers:
                    force=np.zeros(6);mj.mj_contactForce(m,v,i,force);normals[fingers.index(b)]+=max(0.,float(force[0]))
            return normals
        def support(v):return any({int(c.geom1),int(c.geom2)}=={obj,place} and (selected!='sphere' or int(c.dim)==6) for c in v.contact)
        def placement_geometry(v):
            extent=shape_extent(selected,v.geom_xmat[obj].reshape(3,3)[2],m.geom_size[obj])
            gap=float(v.geom_xpos[obj,2]-extent-top)
            xy=float(np.linalg.norm(v.geom_xpos[obj,:2]-target[:2]))
            return extent,gap,xy
        def object_speeds(v):return float(np.linalg.norm(v.qvel[oadr:oadr+3])),float(np.linalg.norm(v.qvel[oadr+3:oadr+6]))
        def contact_snapshot(v):
            return [{'geom1':m.geom(int(c.geom1)).name,'geom2':m.geom(int(c.geom2)).name,'dist_m':float(c.dist)} for c in v.contact]
        def contacts(v,allow_support,allow_fingers=True):
            for c in v.contact:
                g,h=int(c.geom1),int(c.geom2);p={g,h};b1,b2=int(m.geom_bodyid[g]),int(m.geom_bodyid[h]);dist=float(c.dist)
                if p=={place,obj}:require(allow_support and dist>=-.008,'Unexpected destination contact')
                elif pick in p or place in p:raise RuntimeError('Unexpected pickup/destination table contact')
                elif obj in p:
                    other=b2 if g==obj else b1;require(allow_fingers and other in fingers and dist>=-.008,'Unexpected object contact')
                elif (g in tires and h in floor) or (h in tires and g in floor):require(dist>=-.015,'Tire penetration')
                else:require(b1!=0 and b2!=0 and dist>=min(-.004,existing.get(tuple(sorted((g,h))),0.)-.003),'Unexpected floor/self contact')
        lo=np.maximum(m.jnt_range[jids[:7],0],m.actuator_ctrlrange[aids[:7],0])+.01;hi=np.minimum(m.jnt_range[jids[:7],1],m.actuator_ctrlrange[aids[:7],1])-.01
        def carry_metrics():
            f=forces(d);err=float(np.linalg.norm(d.xpos[objbody]-center(d)));lift=float(d.xpos[objbody,2]-z0)
            if fault_spec['kind']=='carry_force' and phase=='REVERSE_TRANSPORT' and speed()>.02 and not report['fault_latched'] and report['injection'] is None:
                require(abs(float(d.ctrl[wheels[0]]))>0 and min(f)>.02,'Carry injection requires actual grasp and motion')
                inject('carry_force',{'observed_left_force_n':0.,'actual_force_n':f});f=[0.,f[1]]
            return {'left_force_n':f[0],'right_force_n':f[1],'center_error_m':err,'lift_m':lift,'force_ok':min(f)>.02,'center_ok':err<=.025,'height_ok':lift>=.045}
        def carry_ok():
            c=carry_metrics();return c['force_ok'] and c['center_ok'] and c['height_ok']
        max_cylinder_carry_tilt=0.
        def object_tilt(v):return cylinder_tilt(float(v.geom_xmat[obj].reshape(3,3)[2,2]))
        def check(mode,allow_support=False,allow_fingers=True):
            nonlocal max_cylinder_carry_tilt
            require(all(np.isfinite(x).all() for x in (d.qpos,d.qvel,d.qacc,d.ctrl)) and np.array_equal(np.asarray(d.warning.number),warnings),'Invalid state or warning')
            R=d.xmat[base].reshape(3,3);tilt=math.degrees(math.acos(np.clip(R[2,2],-1,1)));yaw=abs(math.degrees(math.atan2(R[1,0],R[0,0])));require(tilt<=5 and yaw<=5 and speed()<=.14 and np.linalg.norm(d.qvel[vadr+3:vadr+6])<=.6 and max(abs(d.qvel[wj]))<=1.5,'Base motion limit exceeded')
            dx=float(start[0]-d.xpos[base,0]);require(-.02<=dx<=distance_goal+.04 and abs(d.xpos[base,1]-start[1])<=.035 and abs(d.xpos[base,2]-start[2])<=.04,'Workspace limit exceeded')
            for i,j in enumerate(jids):
                l,h=m.jnt_range[j];tol=.003 if i>=7 else .025;require(l-tol<=d.qpos[qa[i]]<=h+tol,'Joint range exceeded')
            require(max(abs(d.qvel[ja[:7]]))<=2 and abs(d.qpos[qa[-1]]-d.qpos[qa[-2]])<=.008,'Arm velocity/finger asymmetry')
            contacts(d,allow_support,allow_fingers)
            if selected=='cylinder':
                angle=object_tilt(d);require(angle<=(MAX_PLACED_TILT_DEG if mode=='PLACED' else MAX_CARRY_TILT_DEG),'Cylinder tilt limit exceeded')
                if mode=='CARRY':max_cylinder_carry_tilt=max(max_cylinder_carry_tilt,angle)
            if mode=='CARRY':
                c=carry_metrics()
                if not (c['force_ok'] and c['center_ok'] and c['height_ok']):
                    report['first_carry_violation']={**c,'phase':phase,'time_s':float(d.time),'step':report['steps'],'base_xyz_m':d.xpos[base].tolist(),'object_xyz_m':d.xpos[objbody].tolist(),'wheel_command':float(d.ctrl[wheels[0]])}
                    raise RuntimeError('Carry guard failed: '+json.dumps(report['first_carry_violation']))
            elif mode=='LOWER':
                require(np.linalg.norm(d.xpos[objbody]-center(d))<=.025 and min(forces(d))>.02,'Grasp lost during lowering')
                require(placement_geometry(d)[1]>=MIN_LOWER_GAP and not support(d),'Lowering clearance violated; no release')
            elif mode=='RELEASE':require(np.linalg.norm(d.xpos[objbody,:2]-target[:2])<=.025 and d.xpos[objbody,2]>=top+.012,'Object escaped placement zone')
            elif mode=='PLACED':require(support(d) and np.linalg.norm(d.xpos[objbody,:2]-target[:2])<=.02 and d.xpos[objbody,2]>=top+.015,'Placed object not supported or moved')
        def sample():return [float(d.time),*d.xpos[base],speed(),*d.xpos[objbody],*forces(d),float(np.linalg.norm(d.xpos[objbody]-center(d))),float(d.ctrl[wheels[0]]),float(d.ctrl[aids[-1]]),*object_speeds(d)]
        last=home.copy();lastg=0.;stop_ref=None;carry_min=float('inf');carry_max_err=0.;carry_samples=0
        def step(w,cmd,g,mode,allow_support=False,allow_fingers=True):
            nonlocal last,lastg,carry_min,carry_max_err,carry_samples
            if mode=='CARRY':check(mode,allow_support,allow_fingers)
            change=bool(np.max(np.abs(cmd-last))>1e-12 or abs(g-lastg)>1e-12)
            require(guard(w,change,g,stopped(),carry_ok(),report['fault_latched']),'Motion interlock rejected')
            if w!=0:require(np.max(abs(cmd-home))<=1e-12 and max(abs(d.qpos[qa[:7]]-home))<=.04,'Transport posture not held')
            else:
                if change:require(stopped(),'Arm requires stopped base')
            if stop_ref is not None:require(stopped() and np.linalg.norm(d.xpos[base,:2]-stop_ref)<=.02,'Stopped base drift')
            require(np.isfinite(cmd).all() and np.all(cmd>=lo) and np.all(cmd<=hi),'Invalid arm command');check(mode,allow_support,allow_fingers)
            d.ctrl[wheels]=w;d.ctrl[aids[:7]]=cmd;d.ctrl[aids[-1]]=g;last=cmd.copy();lastg=g
            advance();check(mode,allow_support,allow_fingers);record_frame(ren)
            require(np.max(abs(d.qpos[qa[:7]]-cmd))<=.15,'Arm tracking error')
            if stop_ref is not None:require(stopped() and np.linalg.norm(d.xpos[base,:2]-stop_ref)<=.02,'Stopped base drift')
            if mode=='CARRY':
                carry_min=min(carry_min,float(d.xpos[objbody,2]-z0));carry_max_err=max(carry_max_err,float(np.linalg.norm(d.xpos[objbody]-center(d))));carry_samples+=1
        with mj.Renderer(m,height=480,width=640) as ren,(out/'OP010_Motion.csv').open('x',newline='',encoding='utf-8') as f:
            wr=csv.writer(f);wr.writerow(['phase','time_s','base_x','base_y','base_z','base_speed','object_x','object_y','object_z','left_force','right_force','center_error','wheel_cmd','grip_cmd','object_speed_mps','object_angular_speed_rad_s'])
            def mark(name):
                report['phases'][name]={'status':'PASS','base_xyz_m':d.xpos[base].tolist(),'object_xyz_m':d.xpos[objbody].tolist(),'finger_force_n':forces(d),'base_speed_mps':speed()};f.flush()
                cam=mj.MjvCamera();cam.lookat[:]=d.xpos[base]+[.15,.2,.42];cam.distance=2.4;cam.azimuth=135;cam.elevation=-25;ren.update_scene(d,camera=cam);Image.fromarray(ren.render()).save(out/(name+'.png'))
                print('PHASE_END:',name,'OBJECT_Z_M:',float(d.xpos[objbody,2]),'BASE_X_M:',float(d.xpos[base,0]),flush=True)
            def run(name,seconds,fn,gfn,mode,allow_support=False,allow_fingers=True):
                nonlocal phase
                phase=name;n=math.ceil(seconds/dt_s);stride=max(1,round(.05/dt_s))
                for k in range(n):
                    u=(k+1)/n;s=u*u*(3-2*u);step(0.,fn(s),float(gfn(s)),mode,allow_support,allow_fingers)
                    if k%stride==0 or k==n-1:wr.writerow([name,*sample()])
                mark(name)
            require(stopped() and carry_ok(),'Continuous grasp is not stable');run('CARRY_ENTRY_HOLD',1.,lambda s:home,lambda s:0.,'CARRY');print('CONTINUOUS_CARRY_GATE: PASS',flush=True)
            # Longer stationary qualification, no drive if residual creep is excessive.
            phase='LONG_HOLD_QUALIFICATION';stop_ref=d.xpos[base,:2].copy();zref=float(d.xpos[objbody,2]);creep=0.
            for k in range(math.ceil(QUALIFY_SECONDS/dt_s)):
                step(0.,home,0.,'CARRY')
                creep=max(creep,abs(float(d.xpos[objbody,2])-zref))
                if k%max(1,round(.05/dt_s))==0:wr.writerow([phase,*sample()])
                if creep>.002:
                    report['long_hold']={'status':'FAIL','max_height_change_m':creep,'elapsed_s':(k+1)*dt_s,**carry_metrics()}
                    raise RuntimeError('Long hold drift exceeds 2 mm; transport prohibited')
            require(stopped() and carry_ok() and d.xpos[objbody,2]-z0>=.05,'Long hold qualification failed')
            report['long_hold']={'status':'PASS','duration_s':QUALIFY_SECONDS,'max_height_change_m':creep,**carry_metrics()};mark('LONG_HOLD_QUALIFICATION');print('LONG_HOLD_GATE: PASS',json.dumps(report['long_hold']),flush=True)
            stop_ref=None
            phase='REVERSE_TRANSPORT';brake_check=lambda:check('CARRY');begin=float(d.time);done=False;stride=max(1,round(.05/dt_s))
            for k in range(math.ceil(60/dt_s)):
                remaining=distance_goal-float(start[0]-d.xpos[base,0]);w=wheel_command(remaining,float(d.time)-begin)
                if w==0:done=True;break
                step(w,home,0.,'CARRY')
                if k%stride==0:wr.writerow([phase,*sample()])
            require(done,'Transport timeout');mark('REVERSE_TRANSPORT');run('TRANSPORT_STOP',2.,lambda s:home,lambda s:0.,'CARRY');travel=float(start[0]-d.xpos[base,0]);require(stopped() and 1.0<=travel<=distance_goal+.02 and abs(d.xpos[base,0]-DEST_X)<=.02,'Destination stop failed')
            stop_ref=d.xpos[base,:2].copy();report['transport']={'distance_m':travel,'final_speed_mps':speed(),'min_lift_m':carry_min,'max_center_error_m':carry_max_err,'bilateral_samples':carry_samples,'destination_base_error_m':float(abs(d.xpos[base,0]-DEST_X))};print('TRANSPORT_AND_STOP: PASS',json.dumps(report['transport']),flush=True)
            # Plan rotation and lowering using a separate kinematic data object.
            phase='PLAN_PLACE';kin=mj.MjData(m);frozen=d.qpos.copy();kin.qpos[:]=frozen;kin.ctrl[:]=d.ctrl;mj.mj_forward(m,kin);seed=d.qpos[qa[:7]].copy();turn=seed.copy();turn[0]+=math.pi/2;require(np.all(turn>=lo) and np.all(turn<=hi),'Turn outside joint range')
            R0=d.xmat[hand].reshape(3,3).copy();offset=R0.T@(center(d)-d.xpos[hand]);
            def fk(q):
                kin.qpos[:]=frozen;kin.qpos[qa[:7]]=q;mj.mj_forward(m,kin);R=kin.xmat[hand].reshape(3,3).copy();return kin.xpos[hand]+R@offset,R
            def jac(point):
                jp=np.zeros((3,m.nv));jr=np.zeros_like(jp);mj.mj_jac(m,kin,jp,jr,point,hand);return jp[:,ja[:7]],jr[:,ja[:7]]
            # Kinematic clone's held object pose is not moved; ignore object contacts in planning,
            # but all robot/table/floor contacts are checked in the dynamic run.
            def robot_clear():
                for c in kin.contact:
                    g,h=int(c.geom1),int(c.geom2)
                    if obj in (g,h):continue
                    require(pick not in (g,h) and place not in (g,h),'Planned robot/table collision')
                    if (g in tires and h in floor) or (h in tires and g in floor):continue
                    require(m.geom_bodyid[g]!=0 and m.geom_bodyid[h]!=0 and c.dist>=min(-.004,existing.get(tuple(sorted((g,h))),0.)-.003),'Planned robot collision')
            for u in np.linspace(0,1,61):fk(seed+u*(turn-seed));robot_clear()
            run('ARM_TURN',5.,lambda s:seed+s*(turn-seed),lambda s:0.,'CARRY')
            # Replan from actual stopped pose after rotation; fixed calibrated table target.
            phase='PLAN_LOWER';frozen=d.qpos.copy();seed=d.qpos[qa[:7]].copy();R0=d.xmat[hand].reshape(3,3).copy();offset=R0.T@(center(d)-d.xpos[hand]);p0,R=fk(seed);extent,gap,xy=placement_geometry(d);object_offset=d.geom_xpos[obj].copy()-center(d)
            goal=placement_goal(target,extent,object_offset)
            report['placement_plan']={'object_half_extent_z_m':extent,'initial_gap_m':gap,'object_minus_gripper_center_m':object_offset.tolist(),'target_gripper_center_m':goal.tolist(),'nominal_bottom_gap_m':PLACE_CLEARANCE}
            print('PLACEMENT_GEOMETRY:',json.dumps(report['placement_plan']),flush=True)
            require(R[2,2]<-.97 and np.linalg.norm(goal[:2]-p0[:2])<=.035 and .015<=p0[2]-goal[2]<=.12,'Destination outside placement envelope')
            path=[seed.copy()]
            for u in np.linspace(0,1,31)[1:]:path.append(solve_ik(fk,jac,p0+u*(goal-p0),R,path[-1],lo,hi));robot_clear()
            path=np.asarray(path);require(np.max(np.abs(np.diff(path,axis=0)))<=.15,'IK waypoint jump')
            def ramp(s,reverse=False):
                t=(1-s if reverse else s)*(len(path)-1);j=min(int(t),len(path)-2);u=t-j;return path[j]*(1-u)+path[j+1]*u
            print('PLACE_IK: PASS | WAYPOINTS:',len(path),flush=True)
            # Slow descent with live bottom clearance. Stop descent early at 5 mm if XY is valid.
            # No table contact is permitted until release. No extra physics steps on violation.
            phase='LOWER';lower_n=math.ceil(4./dt_s);lower_u=0.;release_cmd=path[0].copy()
            for k in range(lower_n):
                _,gap,xy=placement_geometry(d)
                if gap<=.005:
                    require(release_gap_ok(gap,xy),'Early clearance limit outside release envelope');break
                u=(k+1)/lower_n;s=u*u*(3-2*u);release_cmd=ramp(s);lower_u=s
                step(0.,release_cmd,0.,'LOWER',False)
                if k%stride==0 or k==lower_n-1:wr.writerow([phase,*sample()])
            mark('LOWER');run('PRE_RELEASE',.5,lambda s:release_cmd,lambda s:0.,'LOWER',False)
            # Independent oracle: release only immediately above or on the destination surface.
            zextent,gap,xy=placement_geometry(d)
            if fault_spec['kind']=='release_gap':
                brake_check=lambda:check('LOWER');inject('release_gap',{'actual_gap_m':gap,'observed_gap_m':.020});gap=.020
            require(stopped() and release_gap_ok(gap,xy) and not support(d) and min(forces(d))>.02,'Pre-release placement gate failed');report['pre_release']={'xy_error_m':xy,'bottom_gap_m':gap,'object_half_extent_z_m':zextent,'lower_path_fraction':lower_u};print('PRE_RELEASE_GATE: PASS',json.dumps(report['pre_release']),flush=True)
            run('RELEASE',2.,lambda s:release_cmd,lambda s:255*s,'RELEASE',True);require(support(d) and max(forces(d))<=.02,'Release/support failed');run('PLACEMENT_SETTLE',1.,lambda s:release_cmd,lambda s:255.,'PLACED',True,False)
            run('ARM_RETREAT',3.,lambda s:ramp(lower_u*(1-s)),lambda s:255.,'PLACED',True,False)
            phase='FINAL_HOLD';pstart=d.xpos[objbody].copy();max_hold_drift=0.;max_hold_xy=0.;max_hold_speed=0.;max_hold_angular=0.;max_hold_tilt=0.
            for k in range(math.ceil(3./dt_s)):
                step(0.,path[0],255.,'PLACED',True,False)
                max_hold_drift=max(max_hold_drift,float(np.linalg.norm(d.xpos[objbody]-pstart)))
                linear,angular=object_speeds(d);max_hold_speed=max(max_hold_speed,linear);max_hold_angular=max(max_hold_angular,angular);max_hold_xy=max(max_hold_xy,float(np.linalg.norm(d.xpos[objbody,:2]-target[:2])))
                require(max_hold_drift<=.005 and max_hold_xy<=.02,'Final hold position gate failed')
                if selected=='sphere':require(sphere_stable(max_hold_drift,max_hold_xy,max_hold_speed,max_hold_angular),'Sphere final hold rolling stability failed')
                if selected=='cylinder':
                    max_hold_tilt=max(max_hold_tilt,object_tilt(d));require(max_hold_tilt<=MAX_PLACED_TILT_DEG,'Cylinder final hold stability failed')
                if k%stride==0 or k==math.ceil(3./dt_s)-1:wr.writerow([phase,*sample()])
            mark('FINAL_HOLD')
            if selected=='sphere':
                report['sphere_stability']={'max_hold_speed_mps':max_hold_speed,'max_hold_angular_speed_rad_s':max_hold_angular,'max_hold_drift_m':max_hold_drift,'max_hold_xy_error_m':max_hold_xy,'status':'PASS'}
                print('SPHERE_ROLLING_STABILITY_GATE: PASS',json.dumps(report['sphere_stability']),flush=True)
            elif selected=='cylinder':
                report['cylinder_upright']={'max_carry_tilt_deg':max_cylinder_carry_tilt,'max_hold_tilt_deg':max_hold_tilt,'final_tilt_deg':object_tilt(d),'max_hold_drift_m':max_hold_drift,'max_hold_xy_error_m':max_hold_xy,'status':'PASS'}
                print('CYLINDER_UPRIGHT_GATE: PASS',json.dumps(report['cylinder_upright']),flush=True)
            else:report['cube_stability']={'max_hold_drift_m':max_hold_drift,'max_hold_xy_error_m':max_hold_xy,'status':'PASS'}
            err=float(np.linalg.norm(d.xpos[objbody,:2]-target[:2]));drift=float(np.linalg.norm(d.xpos[objbody]-pstart));require(err<=.02 and drift<=.005 and support(d) and max(forces(d))<=.02 and np.linalg.norm(d.qvel[oadr:oadr+3])<=.01 and np.linalg.norm(d.qvel[oadr+3:oadr+6])<=.1 and stopped(),'Final placement gate failed')
            report['placement']={'xy_error_m':err,'hold_drift_m':drift,'hold_s':3.,'supported':True,'finger_force_n':forces(d),'final_object_xyz_m':d.xpos[objbody].tolist(),'final_base_speed_mps':speed()};print('PLACEMENT_GATE: PASS',json.dumps(report['placement']),flush=True)
            report['final_qpos']=d.qpos.tolist();report['final_qvel']=d.qvel.tolist();report['final_ctrl']=d.ctrl.tolist();report['final_act']=d.act.tolist();report['final_time_s']=float(d.time)
            record_frame(ren,True)
        phase='FINAL_VALIDATION'
        require(abs(float(d.time)-report['steps']*dt_s)<1e-6,'Continuous simulation clock mismatch')
        report['continuous_clock_verified']=True
        protected();inventory(new,newinv);report['source_integrity']='PASS'
        validate_case(report,case)
        report['status']='PASS_CONTINUOUS_MISSION'
    except BaseException as exc:
        report['fault_latched']=True;report['error']=type(exc).__name__+': '+str(exc);report['failed_phase']=phase;print('OP010_BLOCKED:',report['error'],flush=True)
        if d is not None and 'base' in locals() and 'objbody' in locals():
            try:
                snap={**(carry_metrics() if 'carry_metrics' in locals() else {}),'phase':phase,'time_s':float(d.time),'step':report['steps'],'base_xyz_m':d.xpos[base].tolist(),'object_xyz_m':d.xpos[objbody].tolist(),'wheel_command':float(d.ctrl[wheels[0]])}
                if 'placement_geometry' in locals():
                    extent,gap,xy=placement_geometry(d);snap.update(object_half_extent_z_m=extent,bottom_gap_m=gap,placement_xy_error_m=xy,object_speeds=object_speeds(d),contacts=contact_snapshot(d))
                json.dumps(snap,allow_nan=False);report['failure_snapshot']=snap
                print('FAILURE_SNAPSHOT:',json.dumps(snap),flush=True)
            except Exception as diag:report['failure_snapshot_error']=type(diag).__name__+': '+str(diag)
        # The production mission has terminated. For the explicitly expected synthetic
        # sensor fault only, measure zero-command physical braking in this test copy.
        # No retry, reset, new arm target, or release command is allowed.
        if d is not None and wheels:
            d.ctrl[wheels]=0.
        if report['injection'] is not None and fault_spec['error'] in report['error'] and phase==fault_spec['phase'] and d is not None and wheels:
            try:
                inj=report['injection'];require(report['steps']==inj['step'],'Mission stepped after injection')
                if fault_spec['stationary_initial']:
                    require(report['steps']==0 and np.all(d.ctrl[wheels]==0),'Initial rejection moved robot')
                    report['brake_test']={'status':'NOT_NEEDED_INITIAL','steps':0}
                else:
                    require(brake_check is not None,'No validated state checker')
                    brake_check();pos=d.xpos[base].copy();t0=float(d.time);initial_speed=float(np.linalg.norm(d.qvel[vadr:vadr+3]));arm_ctrl=d.ctrl[aids].copy();n=0;max_distance=0.;settled_at=None
                    require((initial_speed>.02 if fault_spec['kind']!='release_gap' else initial_speed<=.01),'Fault injection speed mismatch')
                    def stopped_now():
                        return float(np.linalg.norm(d.qvel[vadr:vadr+3]))<=.01 and float(np.linalg.norm(d.qvel[vadr+3:vadr+6]))<=.05 and float(max(abs(d.qvel[wj])))<=.15
                    with (out/'OP011_Brake.csv').open('x',newline='',encoding='utf-8') as f:
                        wr=csv.writer(f);wr.writerow(['elapsed_s','base_speed_mps','displacement_m','wheel_command','gripper_command'])
                        for k in range(math.ceil(2./dt_s)):
                            require(report['fault_latched'] and np.all(d.ctrl[wheels]==0) and np.array_equal(d.ctrl[aids],arm_ctrl),'Brake output interlock')
                            brake_check();mj.mj_step(m,d);n+=1;brake_steps=n;mj.mj_forward(m,d);brake_check()
                            elapsed=float(d.time)-t0;dist=float(np.linalg.norm(d.xpos[base,:2]-pos[:2]));max_distance=max(max_distance,dist)
                            require(max_distance<=.03,'Brake displacement limit exceeded')
                            if stopped_now():
                                if settled_at is None:settled_at=elapsed
                            else:settled_at=None
                            wr.writerow([elapsed,float(np.linalg.norm(d.qvel[vadr:vadr+3])),dist,float(d.ctrl[wheels[0]]),float(d.ctrl[aids[-1]])])
                    require(settled_at is not None and settled_at<=.5+dt_s and stopped_now(),'Physical stop deadline exceeded')
                    report['brake_test']={'status':'PASS','steps':n,'initial_speed_mps':initial_speed,'stop_time_s':settled_at,'max_displacement_m':max_distance,'final_speed_mps':float(np.linalg.norm(d.qvel[vadr:vadr+3])),'arm_gripper_commands_unchanged':bool(np.array_equal(d.ctrl[aids],arm_ctrl)),'scope':'CONTROLLED_SIMULATED_SENSOR_FAULT_ONLY'}
                    print('PHYSICAL_BRAKE_TEST:',json.dumps(report['brake_test']),flush=True)
            except BaseException as br:
                report['brake_test']={'status':'FAIL','error':type(br).__name__+': '+str(br)}
                print('PHYSICAL_BRAKE_BLOCKED:',report['brake_test']['error'],flush=True)
        if protected:
            try:protected();report['source_integrity']='PASS' 
            except Exception as e:report['source_integrity']='FAIL';report['integrity_error']=str(e)
    finally:
        if d is not None and wheels:d.ctrl[wheels]=0.
        if video is not None:
            try:video.close()
            except Exception as exc:report['video_close_error']=str(exc)
        if d is not None and wheels:d.ctrl[wheels]=0.
        report['final_wheel_commands']=d.ctrl[wheels].tolist() if d is not None and wheels else [];report['post_failure_steps']=brake_steps;report['mission_post_failure_steps']=0;report['motion_executed']=report['steps']>0
        with (out/'OP010_Report.json').open('x',encoding='utf-8') as f:json.dump(report,f,indent=2,allow_nan=False)
        print('PROTECTED_INPUTS_RECHECK:',report['source_integrity'],flush=True);print('REPORT_SAVED:',out/'OP010_Report.json',flush=True);print('PHYSICS_STEPS:',report['steps'],flush=True);print('HARDWARE_INTERFACE_USED: NO',flush=True);print('OP010_RESULT:',report['status'],flush=True)
    return 0 if report['status']=='PASS_CONTINUOUS_MISSION' else 1

def validate_case(r,c):
    require(r['target_shape']==c['shape'] and r['dispatch_source']=='LIVE_RGB_SVM' and r['dispatch_oracle']=='PASS','Dispatch oracle failed')
    require(r['test_case']==c and r['fixture_initialization']['step']==0 and r['initial_state']['time_s']==0.,'Test condition mismatch')
    require(r['continuous_clock_verified'] and not r['object_pose_written_during_motion'] and not r['fault_latched'] and r['source_integrity']=='PASS','Integrity or continuous run failed')
    for a in (r['dispatch_prediction'],r['initial_ai'],r['stopped_ai'],r['approach']):
        require(target_eligible(a['prediction'],a['confidence'],.8,c['shape']),'AI acceptance failed')
    a=r['approach'];g=r['retention'];h=r['long_hold'];t=r['transport'];p=r['placement'];pr=r['pre_release']
    require(.12<=a['travel_m']<=.34 and math.hypot(*a['actual_pick_error_m'][:2])<=.035 and a['final_speed_mps']<=.01,'Approach acceptance failed')
    require(r['alignment_error_m']<=.012 and g['lift_min_m']>=.05 and g['bilateral_fraction']>=.9 and g['hold_duration_s']>=3 and g['height_drift_m']<=.008,'Grasp acceptance failed')
    require(h['status']=='PASS' and h['duration_s']>=30 and h['max_height_change_m']<=.002,'Hold acceptance failed')
    require(t['distance_m']>=1 and t['min_lift_m']>=.045 and t['destination_base_error_m']<=.02 and t['final_speed_mps']<=.01,'Transport acceptance failed')
    require(.001<=pr['bottom_gap_m']<=.012 and pr['xy_error_m']<=.015,'Release acceptance failed')
    require(p['xy_error_m']<=.02 and p['hold_s']>=3 and p['hold_drift_m']<=.005 and p['supported'] and max(p['finger_force_n'])<=.02 and p['final_base_speed_mps']<=.01,'Placement acceptance failed')
    require(all(x==0. for x in r['final_ctrl'][-4:]) and not r['hardware_interface_used'] and not r['training_executed'],'Final output or isolation failed')
    require(len(r['phases'])==18 and all(v['status']=='PASS' for v in r['phases'].values()),'Incomplete phases')
    if c['shape']=='cylinder':
        u=r['cylinder_upright'];require(u['status']=='PASS' and u['max_carry_tilt_deg']<=15 and u['max_hold_tilt_deg']<=5 and u['max_hold_drift_m']<=.005,'Cylinder acceptance failed')
    elif c['shape']=='sphere':
        u=r['sphere_stability'];require(u['status']=='PASS' and sphere_stable(u['max_hold_drift_m'],u['max_hold_xy_error_m'],u['max_hold_speed_mps'],u['max_hold_angular_speed_rad_s']),'Sphere acceptance failed')
    else:
        u=r['cube_stability'];require(u['status']=='PASS' and u['max_hold_drift_m']<=.005 and u['max_hold_xy_error_m']<=.02,'Cube acceptance failed')

OP010C_RUN='OP010C_20261129_203804_1fa007'
OP010C_ZIP='PAI_MM_OP010C_R2_Reproducibility.zip'
OP010C_HASH='296af241961c1175a5330c9e013a54db47c4bbe96132bf75e9d96d3b0a82ee08'
FAULTS=[
 {'id':'F01_no_object','kind':'no_object','shape':'cube','phase':'AI_PROFILE_SELECTION','error':'No unique red object candidate','stationary_initial':True},
 {'id':'F02_initial_low','kind':'initial_low','shape':'cylinder','phase':'AI_PROFILE_SELECTION','error':'AI profile selection rejected','stationary_initial':True},
 {'id':'F03_unknown','kind':'unknown','shape':'sphere','phase':'AI_PROFILE_SELECTION','error':'AI profile selection rejected','stationary_initial':True},
 {'id':'F04_moving_wrong','kind':'moving_wrong','shape':'sphere','phase':'AI_APPROACH','error':'Live AI rejected motion','stationary_initial':False},
 {'id':'F05_moving_low','kind':'moving_low','shape':'cube','phase':'AI_APPROACH','error':'Live AI rejected motion','stationary_initial':False},
 {'id':'F06_carry_force','kind':'carry_force','shape':'cylinder','phase':'REVERSE_TRANSPORT','error':'Carry guard failed','stationary_initial':False},
 {'id':'F07_release_gap','kind':'release_gap','shape':'sphere','phase':'PRE_RELEASE','error':'Pre-release placement gate failed','stationary_initial':False},
]

def verify_repro(root):
    run=local(root/'outputs'/OP010C_RUN); sp=run/'OP010C_Summary.json'; cp=run/'OP010C_Results.csv'; zp=root.parent/OP010C_ZIP
    require(sha(zp)==OP010C_HASH,'OP010C ZIP mismatch')
    s=json.loads(sp.read_text(encoding='utf-8'));cases=make_cases()
    require(s['operation']=='OP010C' and s['status']=='PASS_REPRODUCIBILITY' and s['passed_count']==30 and s['shape_counts']=={x:10 for x in LABELS} and s['model_sha256']==R2_HASH and not s['training_executed'] and not s['not_run'],'OP010C summary gate')
    require(s['planned_cases']==cases and len(s['cases'])==30,'OP010C cases missing')
    hashes={str(p):sha(p) for p in (sp,cp,zp)}
    for c,row in zip(cases,s['cases']):
        p=run/c['case_id']/'OP010_Report.json';h=sha(p);r=json.loads(p.read_text(encoding='utf-8'))
        require(row['case_id']==c['case_id'] and row['qualification']=='PASS' and row['sha256']==h and r['status']=='PASS_CONTINUOUS_MISSION','OP010C case evidence mismatch')
        validate_case(r,c)
        require(r['model_sha256']==R2_HASH and r['candidate_model_sha256']==R2_HASH and r['minimum_live_confidence']>=.8 and r['live_inference_count']>0 and not r['offline_training_executed'] and r['final_wheel_commands']==[0.]*4,'OP010C R2 gate')
        hashes[str(p)]=h
    return hashes

def batch_main(root):
    require(os.name=='nt' and sys.version_info[:3]==(3,13,2),'Expected Windows Python 3.13.2')
    root=local(root);require(root.name==ROOT_NAME,'Unexpected project root')
    batch=local(root/'outputs')/('OP011_'+dt.datetime.now().strftime('%Y%m%d_%H%M%S')+'_'+uuid.uuid4().hex[:6]);batch.mkdir()
    result={'operation':'OP011','status':'BLOCKED','cases':[],'planned_faults':FAULTS,'hardware_interface_used':False,'model_sha256':R2_HASH,'training_executed':False,'scope':'Synthetic input faults; bounded zero-command braking in test copy; no physical robot'}
    try:
        attribute_selftest();archive_preflight(root);fixture_selftest();common_protected(root);qualified=qualified_r2(root);hashes=verify_repro(root);print('OP010C_30_CASE_EVIDENCE: PASS',flush=True)
        output_path_preflight(batch);result['output_path_preflight']='PASS'
        for fault in FAULTS:
            print('=== SAFETY_CASE:',fault['id'],'===',flush=True)
            case=next(c for c in make_cases() if c['case_id']==('sphere_04' if fault['kind']=='moving_wrong' else fault['shape']+'_01'))
            rc=main(root,fault['shape'],batch,case,qualified,fault)
            rp=batch/fault['id']/'OP010_Report.json';r=json.loads(rp.read_text(encoding='utf-8'));b=r['brake_test'];inj=r['injection']
            row={'id':fault['id'],'status':'FAIL','report':str(rp),'sha256':sha(rp),'injection':inj,'error':r.get('error'),'brake_test':b};result['cases'].append(row)
            require(rc==1 and r['status']=='BLOCKED' and r['fault_latched'] and r['source_integrity']=='PASS' and r['failed_phase']==fault['phase'] and inj and inj['kind']==fault['kind'] and r['steps']==inj['step'] and fault['error'] in r['error'],'Expected rejection not established')
            require(r['final_wheel_commands']==[0.]*4 and not r['hardware_interface_used'] and not r['training_executed'] and r['mission_post_failure_steps']==0 and 'RELEASE' not in r['phases'],'Unsafe final outcome')
            if fault['stationary_initial']:require(r['steps']==0 and b['status']=='NOT_NEEDED_INITIAL','Unexpected initial motion')
            else:require(b['status']=='PASS' and b['steps']>0 and b['max_displacement_m']<=.03 and b['final_speed_mps']<=.01 and b['arm_gripper_commands_unchanged'],'Physical brake not qualified')
            recheck_r2(hashes);recheck_r2(qualified[1]);common_protected(root);row['status']='PASS';print('SAFETY_CASE_PASS:',fault['id'],flush=True)
        result['status']='PASS_CONTROLLED_FAULT_TESTS'
    except BaseException as exc:
        result['error']=type(exc).__name__+': '+str(exc);print('OP011_BLOCKED:',result['error'],flush=True)
    finally:
        result['passed_count']=sum(x['status']=='PASS' for x in result['cases'])
        with (batch/'OP011_Summary.json').open('x',encoding='utf-8') as f:json.dump(result,f,indent=2,allow_nan=False)
        print('SAFETY_CASES:',str(result['passed_count'])+'/7',flush=True);print('SUMMARY_SAVED:',batch/'OP011_Summary.json',flush=True);print('OP011_RESULT:',result['status'],flush=True)
    return 0 if result['status']=='PASS_CONTROLLED_FAULT_TESTS' else 1

if __name__=='__main__':
    try:
        require(len(sys.argv)==3 and sys.argv[2]=='SIMULATION_ONLY_CONFIRMED','Explicit simulation-only confirmation required');sys.exit(batch_main(Path(sys.argv[1])))
    except Exception as e:
        print('OP011_BLOCKED:',type(e).__name__,str(e),flush=True);sys.exit(1)
