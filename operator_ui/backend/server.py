#!/usr/bin/env python3
"""Loopback HTTP API + compiled UI. Starting the server never enables hardware."""
from __future__ import annotations
import argparse
import configparser
import hashlib
import json
import math
import mimetypes
import os
from pathlib import Path
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import urlparse,parse_qs,unquote
sys.path.insert(0,str(Path(__file__).resolve().parent))
from core import ROOT,UI,ACTIVE,DEFAULTS,RequestError,TaskManager,absolute,conda_environment,positive,read_json,atomic_json,episodes,episode_dir,raw_root,trash_episode
from commands import conversion_argv,training_argv,remote_training,remote_check,replay_payload,replay_argv,reset_argv
from native_preview import NativeWindowManager
from frames import WebPreview
from pose_paths import resolve_start_pose
from filesystem import browse_paths
from remote_filesystem import browse_remote_paths
from device_settings import public_settings,read_config,save_device_settings
from ssh_auth import askpass_env,take_password
from transfer_commands import transfer_command

from dobot_control.config import update_config,revision,read_ini
DOBOT_SETTINGS = ROOT/'dobot_config/teleop.ini'

class Application:
 def __init__(self,runtime,settings=None,base_url='http://127.0.0.1:4173'):
  self.manager=TaskManager(runtime);self.runtime=Path(runtime);self.settings_file=Path(settings or self.runtime/'settings.json');self.settings={**DEFAULTS,**read_json(self.settings_file,{})};self.mutex=threading.RLock();self.calibration_hash=None;self.inference_payload=None;self.dataset_cache={};self.cpu_previous=None;self.resource_cache=(0,{})
  self.frames_dir=Path('/dev/shm' if Path('/dev/shm').is_dir() else runtime)/('xtrainer-frames-'+str(os.getpid()));self.frames_dir.mkdir(mode=0o700,exist_ok=True)
  self.preview=WebPreview(self.frames_dir)
  self.preview_file=self.preview.path
  self.native_windows=NativeWindowManager(self.runtime,base_url);self.port=urlparse(base_url).port or 4173
 def worker(self,kind,payload=None,resources=(),on_exit=None):
  path=self.runtime/(uuid.uuid4().hex+'.json');atomic_json(path,payload or {})
  python=self.settings['training_python' if kind in {'inference','preflight'} else 'hardware_python']
  return self.manager.start(kind,[python,'-u',str(UI/'backend/worker.py'),kind,'--payload',str(path)],resources=resources,payload=payload,env={'XTRAINER_UI_FRAMES':str(self.frames_dir)},on_exit=on_exit)
 def start_camera_stream(self):
  task=self.manager.snapshot().get('cameras',{})
  if task.get('state')=='stopping':raise RequestError('相机正在关闭，请稍候再试')
  if task.get('state') in ACTIVE:return task
  self.preview.show_img=False
  for path in self.frames_dir.glob('*.rgb'):path.unlink()
  return self.worker('cameras',resources=['camera-stream'])
 def stop_unused_cameras(self):
  with self.mutex:
   m=self.manager
   if self.preview.show_img or m.active('collection') or m.active('inference'):return
   if m.snapshot().get('cameras',{}).get('state') in {'starting','running'}:
    return m.control('cameras','stop')
 def camera_status(self):
  item=self.manager.snapshot().get('cameras',{});data=item.get('telemetry',{});result={}
  now=time.time()
  try:preview_since=self.preview_file.stat().st_mtime
  except FileNotFoundError:preview_since=None
  for name in ['top','wrist']:
   value=data.get('camera_'+name,{'state':'idle'})
   preview=data.get('preview_'+name,{})
   if item.get('state') not in ACTIVE:
    value={**value,'state':'failed' if value.get('error') else 'idle'}
   elif value['state']=='ready' and now-value.get('time',0)>2:
    value={**value,'state':'reconnecting','error':'相机采集帧超时'}
   preview_time=preview.get('time',0)
   has_preview=preview_since is not None and preview_since<=preview_time and value['state'] in {'ready','reconnecting'}
   preview_ready=has_preview and value['state']=='ready' and preview.get('state')=='ready' and now-preview_time<=2
   result[name]={**value,'preview_ready':preview_ready,'preview_stale':has_preview and not preview_ready}
  return result
 def require_cameras(self):
  names={'top':'顶部相机','wrist':'腕部相机'}
  unavailable=[names[name] for name,state in self.camera_status().items() if state['state']!='ready']
  if unavailable:raise RequestError('推理需要两路相机画面。请启动相机预览并等待'+'、'.join(unavailable)+'就绪')
 def serials(self):
  hand=read_ini()['master_hand']
  port=hand.get('device','')
  return [dict(name='主手',port=port,present=bool(port and os.path.exists(port)))]
 def raw_summary(self,path):
  # Dataset scans are bounded to once per second, not per camera request.
  key=str(raw_root(path));cached=self.dataset_cache.get(key)
  if cached and time.monotonic()-cached[0]<1:return cached[1]
  data=episodes(key);task=self.manager.snapshot().get('collection',{});same_root=str(raw_root(task.get('config',{}).get('root',self.settings['collection_root'])))==key
  active=task.get('telemetry',{}).get('episode') if same_root and task.get('state') in ACTIVE and task.get('telemetry',{}).get('recording') else None
  for row in data['episodes']:
   if row['id']==active:row['status']='录制中'
  self.dataset_cache[key]=(time.monotonic(),data);return data
 def resources(self):
  now=time.monotonic()
  if now-self.resource_cache[0]<3:return self.resource_cache[1]
  cpu=None
  try:
   counters=[int(x) for x in Path('/proc/stat').read_text().splitlines()[0].split()[1:]];idle=counters[3]+counters[4];total=sum(counters)
   if self.cpu_previous and total>self.cpu_previous[0]:cpu=round(100*(1-(idle-self.cpu_previous[1])/(total-self.cpu_previous[0])),1)
   self.cpu_previous=(total,idle)
  except (OSError,ValueError,IndexError):pass
  gpu=None
  if shutil.which('nvidia-smi'):
   try:
    out=subprocess.run(['nvidia-smi','--query-gpu=utilization.gpu,memory.used,memory.total,name','--format=csv,noheader,nounits'],capture_output=True,text=True,timeout=2)
    if out.returncode==0:
     values=out.stdout.splitlines()[0].split(',');gpu={'utilization':float(values[0]),'used':float(values[1]),'total':float(values[2]),'name':values[3].strip()}
   except (OSError,ValueError,IndexError,subprocess.TimeoutExpired):pass
  result={'cpu':cpu,'gpu':gpu};self.resource_cache=(now,result);return result
 def logs_snapshot(self):
  with self.manager.lock:return list(self.manager.logs)
 def status(self):
  tasks=self.manager.snapshot()
  return {'tasks':tasks,'logs':self.logs_snapshot(),'cameras':self.camera_status(),'camera_preview':self.preview.show_img and tasks.get('cameras',{}).get('state') in ACTIVE,'serials':self.serials(),'settings':self.settings,'resources':self.resources()}
 def save_calibration(self,body):
  with self.mutex:
   if any(self.manager.active(k) for k in ['scan','debug','collection','inference','calibration','reset','replay']):raise RequestError('请先结束正在使用串口的任务')
   task=self.manager.snapshot().get('calibration',{})
   if task.get('id')!=body.get('id') or task.get('state')!='done' or not task.get('result'):raise RequestError('请先读取有效标定值')
   path=ROOT/'dobot_config/teleop.ini'
   if hashlib.sha256(path.read_bytes()).hexdigest()!=self.calibration_hash:raise RequestError('配置文件已变化，请重新读取标定值')
   data=task['result']
   update_config({'master_hand':{'side':data['side'],'profiles':{data['side']:data['calibration']}}},expected=self.calibration_hash)
   self.calibration_hash=None
   self.manager.log('主手标定已保存，旧配置已备份','calibration')
   return {'saved':True}
 def action(self,route,body):
  m=self.manager
  # Window startup must not hold the device-action mutex or delay Stop requests.
  if route=='/api/cameras/window':
   result=self.native_windows.open(str(body.get('view','')),self.settings['hardware_python'])
   m.log(('已切回' if result['reused'] else '已打开')+'原生相机窗口：'+result['view'],'cameras')
   return result
  with self.mutex:
   if route=='/api/device-settings':
    if body.get('workspace') and m.active('collection'):
     raise RequestError('请先停止采集，再修改工作台空间范围')
    if body.get('camera') and any(m.active(k) for k in ('cameras','collection','inference','preflight')):
     raise RequestError('请先停止相机预览、采集或推理任务，再修改相机序列号')
    if any(m.active(k) for k in ('scan','debug','calibration','collection','inference','reset','replay','pose','preflight')):
     raise RequestError('请先结束设备任务')
    updated=save_device_settings(DOBOT_SETTINGS,body)
    if body.get('camera'):self.inference_payload=None
    return updated
   if route=='/api/config':
    updated=dict(self.settings)
    for key in ('collection_root','dataset_root','checkpoint','state_center'):
     if key in body:updated[key]=str(absolute(body[key]))
    change_hardware_conda='conda_env_dir' in body or 'conda_envs_dir' in body
    if change_hardware_conda:
     hardware_tasks=('cameras','scan','debug','calibration','collection','inference','pose','preflight','reset','replay','replay_inspect','conversion')
     if any(m.active(kind) for kind in hardware_tasks):
      raise RequestError('请先停止相机预览和正在使用数采环境的任务，再修改该环境目录')
     selected=body['conda_env_dir'] if 'conda_env_dir' in body else absolute(body['conda_envs_dir'])/'dobot-crtrainer'
     updated['conda_env_dir'],updated['hardware_python']=conda_environment(selected,'数采和推理 Conda 环境')
    if 'training_conda_env_dir' in body:
     training=m.snapshot().get('training',{})
     if any(m.active(k) for k in ('conversion','preflight','inference')):raise RequestError('请先停止转换或推理')
     if training.get('state') in ACTIVE and not training.get('remote'):
      raise RequestError('请先停止本机训练，再修改训练 Conda 环境目录')
     updated['training_conda_env_dir'],updated['training_python']=conda_environment(body['training_conda_env_dir'],'训练 Conda 环境')
    atomic_json(self.settings_file,updated);self.settings=updated
    if change_hardware_conda or 'training_conda_env_dir' in body:self.inference_payload=None
    return self.settings
   if route=='/api/cameras/start':
    task=self.start_camera_stream()
    self.preview.show_img=True
    return task
   if route=='/api/cameras/stop' or (route=='/api/tasks/control' and body.get('kind')=='cameras' and body.get('op')=='stop'):
    if m.active('inference') or m.active('preflight'):raise RequestError('请先停止推理，再关闭预览')
    self.preview.show_img=False
    return self.stop_unused_cameras() or m.snapshot().get('cameras',{'state':'idle'})
   if route=='/api/scan':return self.worker('scan',resources=['serial','robot'])
   if route=='/api/debug/start':return self.worker('debug',resources=['serial','robot'])
   if route=='/api/calibration/read':
    self.calibration_hash=hashlib.sha256((ROOT/'dobot_config/teleop.ini').read_bytes()).hexdigest();return self.worker('calibration',resources=['serial','robot'])
   if route=='/api/calibration/save':return self.save_calibration(body)
   if route=='/api/robot/reset':
    argv=reset_argv(body,self.settings['hardware_python'])
    return m.start('reset',argv,resources=['robot','serial'],payload={})
   if route in {'/api/replay/inspect','/api/replay/start'}:
    payload=replay_payload(body)
    if route.endswith('inspect'):return self.worker('replay_inspect',payload)
    inspected=m.snapshot().get('replay_inspect',{})
    if inspected.get('state')!='done' or inspected.get('config')!=payload:raise RequestError('请先读取当前轨迹')
    return m.start('replay',replay_argv(payload,self.settings['hardware_python'],self.port),resources=['robot','serial'],payload=payload)
   if route=='/api/collection/start':
    root=absolute(body.get('root',''));task=str(body.get('task') or '').strip()
    if not re.fullmatch(r'[\w.-]+',root.name) or root.name.strip('._-')!=root.name:raise RequestError('数据集名称请使用中文、字母、数字或内部连字符')
    if m.active('conversion'):raise RequestError('正在转换，请等待完成')
    payload={'root':str(root),'task':task,'fps':positive(body.get('fps',30),'采集频率',maximum=60)}
    if payload['fps']!=round(1/read_ini()['robot']['servo_period_s']):raise RequestError('采集频率与配置不一致')
    # Worker accepts dataset root; it creates root/episodes.
    self.start_camera_stream()
    try:
     self.settings['collection_root']=str(root/'episodes');atomic_json(self.settings_file,self.settings)
     return self.worker('collection',payload,resources=['robot','serial'],on_exit=self.stop_unused_cameras)
    except Exception:
     self.stop_unused_cameras()
     raise
   if route=='/api/episodes/delete':
    if m.active('replay') or m.active('replay_inspect'):raise RequestError('请先结束复现任务')
    if m.active('conversion'):raise RequestError('请先停止转换，再修改轨迹')
    root=body.get('root',self.settings['collection_root']);self.dataset_cache.clear()
    task=m.snapshot().get('collection',{});telemetry=task.get('telemetry',{})
    if task.get('state') in ACTIVE and telemetry.get('recording') and str(telemetry.get('episode'))==str(body.get('id','')) and raw_root(root)==raw_root(task.get('config',{}).get('root',self.settings['collection_root'])):
     raise RequestError('该轨迹正在录制或保存，请等待本条轨迹保存完成')
    result=trash_episode(root,body.get('id',''));m.log('轨迹 '+str(body.get('id'))+' 已移入系统回收站','collection');return result
   if route=='/api/conversion/start':
    if m.active('collection'):raise RequestError('请先停止采集，再转换数据')
    body={**body,'source':str(raw_root(body.get('source','')))};taskfile=self.runtime/(uuid.uuid4().hex+'.tasks.jsonl');argv=conversion_argv(body,self.settings['training_python'],taskfile)
    task=m.start('conversion',argv,resources=['dataset-write'],payload=body);m.tasks['conversion']['total_videos']=len(episodes(body['source'])['episodes'])*2;return task
   if route=='/api/training/check-remote':
    password=take_password(body)
    return m.start('remote_check',remote_check(body,password_login=bool(password)),payload=body,env=askpass_env(password))
   if route=='/api/training/transfer':
    password=take_password(body)
    argv,config=transfer_command(body,password_login=bool(password))
    resources=['dataset-write'] if config['direction']=='upload' else []
    return m.start('file_transfer',argv,resources=resources,payload=config,env=askpass_env(password))
   if route=='/api/training/start':
    password=take_password(body)
    remote=body.get('mode')=='remote'
    if body.get('policy')=='π0.5' and not remote:raise RequestError('π0.5 仅支持远程训练')
    if remote:argv=remote_training(body,password_login=bool(password))
    else:
     dataset=absolute(body.get('dataset',''),exists=True)
     if not (dataset/'meta/info.json').is_file():raise RequestError('训练目录缺少 meta/info.json')
     if absolute(body.get('output','')).exists():raise RequestError('训练输出目录已存在，请更换输出目录')
     argv=training_argv(body,self.settings['training_python'])
    task=m.start('training',argv,resources=[] if remote else ['gpu'],payload=body,remote=remote,env=askpass_env(password) if remote else None);m.tasks['training']['target_steps']=positive(body.get('params',{}).get('steps'),'训练步数');return task
   if route in {'/api/inference/check','/api/inference/start','/api/pose'}:
    policy=body.get('policy','ACT')
    if policy not in {'ACT','π0.5'}:raise RequestError('不支持的推理策略')
    if policy=='π0.5':
     mode=body.get('taskMode','fixed')
     if mode not in {'fixed','segmented_cosmetics'}:raise RequestError('无效任务模式')
     if mode=='fixed' and not str(body.get('prompt') or '').strip():raise RequestError('请填写 π0.5 推理任务提示词')
    payload={**body,'checkpoint':str(absolute(body.get('checkpoint',''),exists=True))}
    if body.get('initialPose'):payload['state_center']=str(absolute(body.get('state_center',''),exists=True))
    payload['revision']=revision()
    payload['device']=body.get('device','cuda')
    payload['artifacts']={str(f):[f.stat().st_size,f.stat().st_mtime_ns] for f in Path(payload['checkpoint']).iterdir() if f.is_file()}
    if payload.get('initialPose'):payload['pose_revision']=revision(Path(payload['state_center']))
    if int(body.get('fps',30))!=round(1/read_ini()['robot']['servo_period_s']):raise RequestError('控制频率与配置不一致')
    payload['fps']=positive(body.get('fps',30),'控制频率',maximum=60)
    if payload.get('actionMode','absolute') !='absolute':raise RequestError('无效推理动作表示')
    if payload.get('device','cuda') not in {'cpu','cuda'}:raise RequestError('不支持的计算设备')
    if route=='/api/pose':return self.worker('pose',payload,resources=['robot'])
    self.require_cameras()
    payload['camera_session']=m.snapshot()['cameras']['id']
    if route.endswith('check'):
     task=self.worker('preflight',payload,resources=['robot','gpu']);self.inference_payload=payload;return task
    previous=m.snapshot().get('preflight',{})
    if previous.get('state')!='done' or not (previous.get('result') or {}).get('ok') or payload!=self.inference_payload:raise RequestError('请对当前配置重新执行运行前检查')
    return self.worker('inference',payload,resources=['robot','serial','gpu'])
   if route=='/api/tasks/control':
    if body.get('kind')=='cameras':raise RequestError('请使用相机操作接口')
    kind,op=str(body.get('kind')),str(body.get('op'))
    result=m.control(kind,op)
    return result
   raise RequestError('未知操作')

class Handler(BaseHTTPRequestHandler):
 server_version='CRtrainerLocal/1.0'
 def log_message(self,*_):pass
 @property
 def app(self):return self.server.app
 def send(self,code,payload,mime='application/json; charset=utf-8'):
  if not isinstance(payload,bytes):payload=json.dumps(payload,ensure_ascii=False).encode()
  self.send_response(code);self.send_header('Content-Type',mime);self.send_header('Content-Length',str(len(payload)));self.send_header('Cache-Control','no-store');self.send_header('X-CRtrainer-Service','1');self.end_headers()
  try:self.wfile.write(payload)
  except (BrokenPipeError,ConnectionResetError):pass
 def guard(self):
  host=self.headers.get('Host','').split(':')[0]
  if host not in {'127.0.0.1','localhost'}:raise RequestError('仅接受本机访问')
  origin=self.headers.get('Origin')
  if origin:
   parsed=urlparse(origin)
   if parsed.scheme!='http' or parsed.hostname not in {'127.0.0.1','localhost'} or parsed.port!=self.server.server_port:raise RequestError('请求来源不匹配')
 def do_GET(self):
  try:
   self.guard();parsed=urlparse(self.path);path=unquote(parsed.path);q=parse_qs(parsed.query)
   if path=='/api/health':return self.send(200,{'service':'crtrainer','version':1,'root':str(ROOT)})
   if path=='/api/status':return self.send(200,self.app.status())
   if path=='/api/device-settings':
    settings=self.app.settings
    environment=settings.get('conda_env_dir','')
    training_environment=settings.get('training_conda_env_dir','')
    if not environment and settings.get('conda_envs_dir'):
     environment=str(Path(settings['hardware_python']).parent.parent)
    if not training_environment and settings.get('conda_envs_dir'):
     training_python=Path(settings['training_python'])
     if training_python.parent.name=='bin':
      training_environment=str(training_python.parent.parent)
    return self.send(200,{**public_settings(read_config(DOBOT_SETTINGS)),
     'conda_env_dir':environment,'training_conda_env_dir':training_environment,
     'conda_envs_dir':settings.get('conda_envs_dir','')})
   if path=='/api/filesystem':
    return self.send(200,browse_paths(q.get('path',[''])[0],kind=q.get('kind',['directory'])[0],suffix=q.get('suffix',[''])[0],hidden=q.get('hidden',['0'])[0]=='1',search=q.get('search',[''])[0],offset=int(q.get('offset',['0'])[0])))
   if path=='/api/episodes':return self.send(200,self.app.raw_summary(q.get('root',[self.app.settings['collection_root']])[0]))
   if path=='/api/dataset':
    root=absolute(q.get('root',[self.app.settings['dataset_root']])[0]);info=read_json(root/'meta/info.json',{});return self.send(200,{'root':str(root),'info':info,'exists':bool(info)})
   if path=='/api/inference/start-pose':
    checkpoint=q.get('checkpoint',[''])[0];dataset=q.get('dataset',[self.app.settings['dataset_root']])[0]
    return self.send(200,resolve_start_pose(checkpoint,dataset,self.app.settings['state_center']))
   if path.startswith('/api/cameras/') and path.endswith('.jpg'):
    name=path.rsplit('/',1)[1][:-4]
    if name not in {'top','wrist'}:raise RequestError('未知相机')
    file=self.app.frames_dir/(name+'.jpg')
    camera=self.app.camera_status()[name]
    can_show=camera['preview_ready'] or (q.get('hold')==['1'] and camera['preview_stale'])
    if not can_show or not file.is_file():return self.send(503,{'error':'相机预览未就绪'})
    return self.send(200,file.read_bytes(),'image/jpeg')
   if path=='/api/episode/image':
    p=episode_dir(q.get('root',[self.app.settings['collection_root']])[0],q.get('id',[''])[0]);view=q.get('view',['top'])[0]
    if view not in {'top','wrist'}:raise RequestError('无效视角')
    files=sorted((p/'images'/view/'rgb').glob('*.jpg'));file=files[0] if files else None
    if not file or file.is_symlink() or not file.resolve().is_relative_to(p):return self.send(404,{'error':'无参考帧'})
    return self.send(200,file.read_bytes(),'image/jpeg')
   if path.startswith('/api/'):return self.send(404,{'error':'接口不存在'})
   root=UI/'dist/client';file=(root/path.lstrip('/')).resolve()
   if not file.is_relative_to(root.resolve()):return self.send(403,{'error':'无效路径'})
   if not file.is_file():file=root/'index.html' if '.' not in path.rsplit('/',1)[-1] else file
   if not file.is_file():return self.send(404,{'error':'文件不存在，请先构建前端'})
   return self.send(200,file.read_bytes(),mimetypes.guess_type(str(file))[0] or 'application/octet-stream')
  except (RequestError,OSError,ValueError) as exc:self.send(400,{'error':str(exc)})
 def do_POST(self):
  try:
   self.guard();length=int(self.headers.get('Content-Length',0))
   if not 0<length<=262144:raise RequestError('请求长度无效')
   if 'application/json' not in self.headers.get('Content-Type',''):raise RequestError('请求必须为 JSON')
   data=json.loads(self.rfile.read(length))
   if not isinstance(data,dict):raise RequestError('请求必须为对象')
   path=urlparse(self.path).path
   if path=='/api/filesystem/remote':return self.send(200,browse_remote_paths(data))
   result=self.app.action(path,data);self.send(200,result)
  except (RequestError,OSError,ValueError,KeyError) as exc:self.send(400,{'error':str(exc)})
  except Exception as exc:self.app.manager.log(str(exc),level='ERROR');self.send(500,{'error':str(exc)})

def main():
 parser=argparse.ArgumentParser();parser.add_argument('--port',type=int,default=4173);parser.add_argument('--runtime',type=Path,default=UI/'backend/runtime');parser.add_argument('--settings',type=Path);args=parser.parse_args()
 app=Application(args.runtime,args.settings,base_url=f'http://127.0.0.1:{args.port}');server=ThreadingHTTPServer(('127.0.0.1',args.port),Handler);server.daemon_threads=True;server.app=app
 def stop(*_):threading.Thread(target=server.shutdown,daemon=True).start()
 for sig in (signal.SIGINT,signal.SIGTERM,signal.SIGHUP):signal.signal(sig,stop)
 print(f'CRtrainer 服务已启动：http://127.0.0.1:{server.server_port}/（设备尚未启动）',flush=True)
 try:server.serve_forever()
 finally:
  app.manager.shutdown();server.server_close()
  for task in app.manager.tasks.values():
   p=task.get('process')
   if p and p.poll() is None:
    try:p.wait(timeout=12)
    except subprocess.TimeoutExpired:pass
  shutil.rmtree(app.frames_dir,ignore_errors=True)
if __name__=='__main__':main()
