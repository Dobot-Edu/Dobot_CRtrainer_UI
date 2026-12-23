"""Validated argv builders; user input is never executed by a local shell."""
import base64
import json
from pathlib import Path
import re
import shlex
import sys
from core import ROOT,RequestError,absolute,positive

def replay_payload(data):
 episode=absolute(data.get('episode',''),exists=True)
 if not (episode/'frames.jsonl').is_file():raise RequestError('请选择包含 frames.jsonl 的单条轨迹')
 return {'episode':str(episode),'stamp':(episode/'frames.jsonl').stat().st_mtime_ns}

def replay_argv(payload,python,ui_port=4173):
 return [str(python),'-u',str(ROOT/'scripts/replay_trajectory.py'),payload['episode'],'--execute']

def reset_argv(data,python):
 return [str(python),'-u',str(ROOT/'scripts/restore_initial_pose.py'),'--execute','--velocity','10','--acceleration','10']

REMOTE_RUNNER=r'''
import base64,json,os,sys,signal,subprocess,select,time
cfg=json.loads(base64.b64decode(sys.argv[1]));p=subprocess.Popen(cfg['argv'],cwd=cfg['cwd'],env={**os.environ,'XTRAINER_PROJECT_ROOT':cfg['cwd']},start_new_session=True)
stopping=None
try:
 while p.poll() is None:
  ready,_,_=select.select([sys.stdin],[],[],.25)
  if ready:
   line=sys.stdin.readline()
   op=json.loads(line).get('op') if line else 'stop'
   if op=='pause':os.killpg(p.pid,signal.SIGSTOP)
   elif op=='resume':os.killpg(p.pid,signal.SIGCONT)
   elif op=='stop' and stopping is None:
    os.killpg(p.pid,signal.SIGCONT);os.killpg(p.pid,signal.SIGINT);stopping=time.monotonic()
  if stopping and time.monotonic()-stopping>6:os.killpg(p.pid,signal.SIGKILL)
  if stopping:time.sleep(.05)
 print('@xtrainer:'+json.dumps({'event':'remote_exit','data':{'code':p.returncode}}),flush=True)
 sys.exit(p.returncode)
finally:
 if p.poll() is None:
  os.killpg(p.pid,signal.SIGCONT);os.killpg(p.pid,signal.SIGINT)
  try:p.wait(timeout=5)
  except subprocess.TimeoutExpired:os.killpg(p.pid,signal.SIGKILL);p.wait()
'''

def ssh_target(remote):
 host=str(remote.get('host',''));user=str(remote.get('user',''))
 if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.:-]*',host) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_-]*',user):raise RequestError('请填写有效的 SSH 服务器地址和用户名')
 return user+'@'+host

def ssh_prefix(remote, *, password_login=False):
 argv=['ssh','-T','-o','StrictHostKeyChecking=yes','-o','ClearAllForwardings=yes',
       '-o','ConnectTimeout=7','-o','ServerAliveInterval=3','-o','ServerAliveCountMax=2']
 if password_login:
  argv+=['-o','BatchMode=no','-o','PreferredAuthentications=password','-o','NumberOfPasswordPrompts=1']
 else:
  argv+=['-o','BatchMode=yes']
 return argv+['-p',str(positive(remote.get('port',22),'SSH端口',maximum=65535)),ssh_target(remote)]

def training_argv(data,python,root=ROOT,dataset=None):
 policy=data.get('policy','ACT')
 if policy=='π0.5' and (data.get("mode")!="remote" or dataset is None):raise RequestError("π0.5 仅支持远程训练")
 if policy not in {'ACT','π0.5'}:raise RequestError('不支持的策略')
 params=data.get('params',{});output=absolute(data.get('output',''));dataset=absolute(dataset or data.get('dataset',''))
 argv=[str(python),'-u',str(Path(root)/'ModelTrain'/('train_act.py' if policy=='ACT' else 'train_pi0.5.py')),'--dataset-root',str(dataset),'--output-dir',str(output),'--job-name',str(data.get('job','xtrainer')).strip()]
 if not argv[-1]:raise RequestError('实验名称不能为空')
 for key,flag in [('batch','batch-size'),('steps','steps'),('workers','num-workers'),('chunk','chunk-size'),('save','save-freq'),('log','log-freq')]:
  argv+=['--'+flag,str(positive(params.get(key),'训练参数 '+key,zero=key=='workers'))]
 if policy=='π0.5':argv+=['--pretrained-path',str(absolute(data.get('pretrained','')))]
 return argv

def remote_training(data, *, password_login=False):
 remote=data.get('remote',{});root=absolute(remote.get('root',''));python=absolute(remote.get('python',''));dataset=absolute(remote.get('path',''))
 if data.get('policy')=='π0.5':
  import socket,ipaddress
  host=str(remote.get('host','')).strip().lower()
  if host in {'localhost',socket.gethostname().lower()}:
   raise RequestError('π0.5 训练需指定另一台主机')
  try:address=ipaddress.ip_address(host)
  except ValueError:address=None
  if address and (address.is_loopback or address.is_unspecified):
   raise RequestError('π0.5 训练需指定另一台主机')
 argv=training_argv(data,python,root,dataset)
 payload=base64.b64encode(json.dumps({'argv':argv,'cwd':str(root)}).encode()).decode()
 return ssh_prefix(remote,password_login=password_login)+[shlex.join([str(python),'-u','-c',REMOTE_RUNNER,payload])]

def remote_check(data, *, password_login=False):
 remote=data.get('remote',{})
 python=str(absolute(remote['python'])) if remote.get('python') else 'python3'
 root=str(absolute(remote['root'])) if remote.get('root') else ''
 dataset=str(absolute(remote['path'])) if remote.get('path') else ''
 code='''
import json
from pathlib import Path
import sys

root,dataset=sys.argv[1:]
if root and not Path(root,"ModelTrain/train_act.py").is_file():
 sys.exit("远程项目目录缺少 ModelTrain/train_act.py")
if dataset and not Path(dataset,"meta/info.json").is_file():
 sys.exit("远程数据集目录缺少 meta/info.json")
print("@xtrainer:"+json.dumps({"event":"result","data":{"python":sys.executable,"dataset":dataset,"ok":True}}),flush=True)
print("@xtrainer:"+json.dumps({"event":"remote_exit","data":{"code":0}}),flush=True)
'''
 return ssh_prefix(remote,password_login=password_login)+[shlex.join([python,'-c',code,root,dataset])]

def conversion_argv(data,python,taskfile=None):
 from core import raw_root,episodes
 source=raw_root(data.get("source",""))
 dest=absolute(data.get("destination",""))
 if source.name!="episodes" or not source.is_dir():raise RequestError("请选择任务下的 episodes 目录")
 if dest.exists():raise RequestError("输出目录已存在")
 if source==dest or source in dest.parents or dest in source.parents:raise RequestError("输入输出目录不能相互包含")
 if data.get("actionMode","abs")!="abs":raise RequestError("CR5A 仅支持绝对 TCP 动作")
 rows=episodes(source)["episodes"]
 if any(row["status"] in {"录制中","写入中","状态未知"} for row in rows):raise RequestError("存在未完成的轨迹")
 if not any(row["status"]=="已保存" for row in rows):raise RequestError("没有可用轨迹")
 argv=[str(python),"-u",str(ROOT/"data_collection/convert_to_lerobot.py"),"--no-overwrite","--use-videos","--video-encoding-batch-size","1","--dataset-dir",str(source.parent.parent),"--task",source.parent.name,"--output-dir",str(dest),"--repo-id","local/"+dest.name,"--fps",str(positive(data.get("fps",30),"FPS",maximum=60))]
 if data.get("taskMode")=="cosmetics":
  return argv+["--cosmetics-stage-labels"]
 prompt=str(data.get("prompt","")).strip()
 if not prompt or data.get("taskMode","single")!="single":raise RequestError("请填写任务提示词或选择质检分段")
 return argv+["--no-cosmetics-stage-labels","--task-prompt",prompt]
