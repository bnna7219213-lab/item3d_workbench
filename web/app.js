import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { OBJLoader } from 'three/addons/loaders/OBJLoader.js';

const $ = id => document.getElementById(id);
const view = $('view');

// ---------- three.js 场景 ----------
const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
renderer.setPixelRatio(window.devicePixelRatio);
renderer.setClearColor(0x0e1014, 1);
view.appendChild(renderer.domElement);

const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(40, 1, 0.1, 5000);
camera.position.set(0, 0, 420);

const controls = new OrbitControls(camera, renderer.domElement);
controls.enableDamping = true;
controls.dampingFactor = 0.08;

scene.add(new THREE.AmbientLight(0xffffff, 0.55));
const key = new THREE.DirectionalLight(0xffffff, 1.1); key.position.set(200, 260, 320); scene.add(key);
const fill = new THREE.DirectionalLight(0x9db4ff, 0.5); fill.position.set(-260, -120, 180); scene.add(fill);
const rim = new THREE.DirectionalLight(0xffffff, 0.4); rim.position.set(0, 120, -300); scene.add(rim);

let current = null;       // 当前模型
let spinOn = false;
const VIEWS = {
  front: [0, 0, 1], three_quarter_L: [-0.7, 0, 0.7], three_quarter_R: [0.7, 0, 0.7],
  back: [0, 0, -1], top_tilt: [0, 0.85, 0.5], profile_R: [1, 0, 0],
};

function resize() {
  const w = view.clientWidth, h = view.clientHeight;
  renderer.setSize(w, h);
  camera.aspect = w / h; camera.updateProjectionMatrix();
}
window.addEventListener('resize', resize);
new ResizeObserver(resize).observe(view);
resize();

function animate() {
  requestAnimationFrame(animate);
  if (spinOn && current) current.rotation.y += 0.008;
  controls.update();
  renderer.render(scene, camera);
}
animate();

function clearModel() {
  if (current) { scene.remove(current); current = null; }
}

function setView(name) {
  const v = VIEWS[name]; if (!v || !current) return;
  const dir = new THREE.Vector3(...v).normalize();
  const box = new THREE.Box3().setFromObject(current);
  const size = box.getSize(new THREE.Vector3()).length();
  camera.position.copy(dir.multiplyScalar(size * 1.1));
  controls.target.set(0, 0, 0); controls.update();
  document.querySelectorAll('.toolbar [data-v]').forEach(b =>
    b.classList.toggle('on', b.dataset.v === name));
}

function fitCamera(obj) {
  const box = new THREE.Box3().setFromObject(obj);
  const c = box.getCenter(new THREE.Vector3());
  obj.position.sub(c);                       // 居中
  const size = box.getSize(new THREE.Vector3()).length();
  camera.position.set(0, 0, size * 1.1);
  controls.target.set(0, 0, 0); controls.update();
}

// ---------- 加载产物 ----------
let jobId = null;
function loadArtifacts(jid, arts = []) {
  jobId = jid;
  $('empty').style.display = 'none';
  const base = `/artifacts/${jid}/`;
  const loader = new OBJLoader();
  loader.load(base + 'item_model.obj', obj => {
    const texLoader = new THREE.TextureLoader();
    texLoader.load(base + 'item_texture.png', tex => {
      tex.colorSpace = THREE.SRGBColorSpace;
      // 法线贴图是 relief 模式的附加产物；旧产物没有这个文件，加载失败就按原样显示
      const apply = nmap => {
        obj.traverse(child => {
          if (child.isMesh) {
            child.material = new THREE.MeshStandardMaterial({
              map: tex, side: THREE.DoubleSide, roughness: 0.75, metalness: 0.05,
            });
            if (nmap) child.material.normalMap = nmap;
          }
        });
        clearModel(); scene.add(obj); current = obj; fitCamera(obj); setView('front');
      };
      texLoader.load(base + 'item_normal.png', nm => { nm.colorSpace = THREE.NoColorSpace; apply(nm); },
                     undefined, () => apply(null));
    });
  });
  // 下载链接
  $('dlObj').onclick = () => window.open(base + 'item_model.obj');
  $('dlMtl').onclick = () => window.open(base + 'item_model.mtl');
  $('dlTex').onclick = () => window.open(base + 'item_texture.png');
  $('dlZip').onclick = () => window.open(`/api/download/${jid}`);
  ['dlObj', 'dlMtl', 'dlTex', 'dlZip'].forEach(id => $(id).style.display = '');
  // 管线信息：LOD 面数与减面器（web 控制台可直接看到 pymeshlab 是否生效）
  fetch(base + 'report.json').then(r => r.json()).then(rep => {
    const ex = rep.extra || {};
    const lods = ex.lods || [];
    const src = (ex.lod_src || []).slice(1).join(' / ') || '';
    const box = $('meta');
    box.style.display = '';
    box.textContent = 'LOD：' + (lods.length ? lods.join(' / ') + ' 面' : '-') +
                      (src ? ' · 减面：' + src : '');
  }).catch(() => {});
  // scene 模式附带深度图：下载按钮 + 左侧缩略图
  const hasDepth = arts.indexOf('item_depth.png') >= 0;
  $('dlDepth').style.display = hasDepth ? '' : 'none';
  $('dlDepth').onclick = () => window.open(base + 'item_depth.png');
  $('depthBox').style.display = hasDepth ? '' : 'none';
  if (hasDepth) $('depthImg').src = base + 'item_depth.png';
}

// ---------- 上传 / 生成 ----------
function setStatus(msg, cls = '') {
  $('status').textContent = msg; $('status').className = 'status ' + cls;
}
function setProgress(p, stage) {
  $('bar').style.width = p + '%';
  $('stage').textContent = stage ? `阶段：${stage}` : '';
}

function generate(file) {
  setStatus('上传中…');
  setProgress(3, '上传');
  $('scope').style.display = 'none';
  const fd = new FormData();
  fd.append('image', file);
  fd.append('mode', mode);
  fetch('/api/generate', { method: 'POST', body: fd })
    .then(r => r.json())
    .then(d => { if (!d.job) throw new Error(d.error || '上传失败'); poll(d.job); })
    .catch(e => setStatus('上传失败：' + e.message, 'err'));
}

function poll(job) {
  const timer = setInterval(() => {
    fetch('/api/job/' + job).then(r => r.json()).then(s => {
      setProgress(s.progress || 0, s.stage);
      if (s.status === 'done') {
        clearInterval(timer);
        const w = s.warnings || [];
        const box = $('scope');
        if (w.length) {
          setStatus('完成（有范围提示）', 'warn');
          box.style.display = '';
          box.textContent = '';
          w.concat(s.hints || []).forEach(t => {
            const d = document.createElement('div'); d.textContent = '· ' + t; box.appendChild(d);
          });
        } else {
          setStatus('完成 ✓', 'ok');
          box.style.display = 'none';
        }
        loadArtifacts(job, s.artifacts || []);
      } else if (s.status === 'error') {
        clearInterval(timer);
        setStatus('失败：' + (s.error || '未知'), 'err');
      } else {
        setStatus('后台重建中…');
      }
    }).catch(() => {});
  }, 400);
}

// 拖拽
const drop = $('drop');
drop.onclick = () => $('file').click();
$('file').onchange = e => e.target.files[0] && generate(e.target.files[0]);
['dragenter', 'dragover'].forEach(ev => drop.addEventListener(ev, e => {
  e.preventDefault(); drop.classList.add('over');
}));
['dragleave', 'drop'].forEach(ev => drop.addEventListener(ev, e => {
  e.preventDefault(); drop.classList.remove('over');
}));
drop.addEventListener('drop', e => {
  const f = e.dataTransfer.files[0]; if (f) generate(f);
});
// 整个右侧区也可拖拽
view.addEventListener('dragover', e => e.preventDefault());
view.addEventListener('drop', e => {
  e.preventDefault(); const f = e.dataTransfer.files[0]; if (f) generate(f);
});

// 示例
const SAMPLES = ['I01_sword', 'I02_shield', 'I03_potion', 'I04_gem',
  'I05_coin', 'I06_ring', 'I07_scroll', 'I08_key',
  'I09_bow', 'I10_helmet', 'I11_spellbook', 'I12_crystal'];
const sbox = $('samples');
SAMPLES.forEach(n => {
  const img = document.createElement('img');
  img.src = '/samples/' + n + '.png';
  img.title = n.slice(4);
  img.onclick = () => {
    document.querySelectorAll('.samples img').forEach(i => i.classList.remove('active'));
    img.classList.add('active');
    fetch('/samples/' + n + '.png')
      .then(r => r.blob())
      .then(b => generate(new File([b], n + '.png', { type: 'image/png' })));
  };
  sbox.appendChild(img);
});

// 视角按钮
document.querySelectorAll('.toolbar [data-v]').forEach(b =>
  b.onclick = () => setView(b.dataset.v));
$('spin').onclick = () => {
  spinOn = !spinOn; $('spin').classList.toggle('on', spinOn);
};

// ---------- 重建模式 ----------
let mode = 'relief';
const MODE_HINT = {
  relief: '浮雕板件：单个 UI 元素 / 图标 → 板件 + 倒角 + 亮度浮雕（默认）。',
  scene: '景物景深：整幅景物 / 场景照片 → 2.5D 景深浮雕板（单视角，不是真 3D 场景；需已下载深度模型）。',
};
document.querySelectorAll('#modes button').forEach(b => {
  b.onclick = () => {
    mode = b.dataset.m;
    document.querySelectorAll('#modes button').forEach(x => x.classList.toggle('on', x === b));
    $('modehint').textContent = MODE_HINT[mode];
  };
});
$('modehint').textContent = MODE_HINT.relief;

// 运行环境能力（/api/health）：pymeshlab 是否生效、深度模型是否就绪
fetch('/api/health').then(r => r.json()).then(h => {
  const parts = [
    'pymeshlab ' + (h.pymeshlab ? (h.pymeshlab_version || '可用') : '未装（回退 fast-simplification）'),
    '深度模型 ' + (h.depth_model ? '就绪' : '未下载'),
  ];
  const box = $('caps');
  box.style.display = '';
  box.textContent = parts.join(' · ');
}).catch(() => {});
