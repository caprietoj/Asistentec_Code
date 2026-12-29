// Luces, cámara e interpretación: convierte lo que hace el asistente en gestos del personaje.
import {
  NeutralToneMapping, CanvasTexture, Color, DirectionalLight, Group, Mesh, MeshBasicMaterial, PCFShadowMap, PerspectiveCamera, PlaneGeometry,
  PMREMGenerator, Scene, WebGLRenderer, type BufferGeometry, type Material, type Texture,
} from "three";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";
import type { Character } from "../api";
import { isPhone } from "../phone";
import type { Phase } from "../store";
import { level } from "../voice";
import { BUILD, type Rig } from "./cast";
import { detail } from "./parts";
import { using } from "./sculpt";

interface Pose { nod: number; tilt: number; turn: number; shut: number; left: [number, number, number]; right: [number, number, number]; gaze?: [number, number] }

// Giros de cada brazo: hacia delante, sobre sí mismo y hacia fuera.
const POSES: Record<Phase, Pose> = {
  idle: { nod: 0, tilt: 0, turn: 0, shut: 0, left: [0, 0, 0], right: [0, 0, 0] },
  waiting: { nod: 0.2, tilt: 0.07, turn: 0, shut: 1, left: [-0.25, 0.3, -0.1], right: [-0.25, -0.3, 0.1] },
  listening: { nod: 0.03, tilt: -0.13, turn: -0.12, shut: -0.05, left: [-0.1, 0, 0], right: [0.85, 0, 1.72] },
  hearing: { nod: 0.03, tilt: -0.13, turn: -0.12, shut: 0, left: [-0.1, 0, 0], right: [0.85, 0, 1.72] },
  thinking: { nod: -0.07, tilt: 0.1, turn: 0.18, shut: 0.12, left: [-1.95, 0.75, 0.2], right: [-0.35, -0.6, 0], gaze: [0.45, 0.65] },
  speaking: { nod: 0, tilt: 0, turn: 0, shut: 0, left: [-0.55, 0.1, -0.3], right: [-0.55, -0.1, 0.3] },
};

const SHARP = [2, 1.5, 1.15, 1]; // puntos por píxel en cada escalón de calidad del teléfono
const REST = 25_000; // sin hacer nada este rato, el teléfono dibuja la mitad y ahorra batería

export class Stage {
  private renderer: WebGLRenderer;
  private scene = new Scene();
  private camera = new PerspectiveCamera(24, 1, 1, 40);
  private figure = new Group();
  private rig: Rig;
  private pose: Pose = structuredClone(POSES.idle);
  private open = 0;
  private heard = 0;
  private gaze = { x: 0, y: 0, toX: 0, toY: 0 };
  private blink = 2;
  private glance = 5;
  private last = 0;
  private frame = 0;
  private still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  private size: ResizeObserver;
  // En el teléfono la calidad baja un escalón si la pantalla no llega a dibujarlo con soltura.
  private tier = 0;
  private pace: number[] = [];
  private beat = 0; // último refresco de la pantalla, se dibuje o no
  private born = performance.now();
  private awake = performance.now(); // la última vez que pasó algo
  private count = 0;
  phase: Phase = "idle";

  constructor(private canvas: HTMLCanvasElement, who: Character, pieces: BufferGeometry[]) {
    const r = (this.renderer = new WebGLRenderer({ canvas, alpha: true, antialias: true, powerPreference: isPhone ? "default" : "low-power" }));
    detail.layers = isPhone ? 9 : 18;
    r.toneMapping = NeutralToneMapping;
    r.toneMappingExposure = 1.08;
    r.shadowMap.enabled = true;
    r.shadowMap.type = PCFShadowMap;
    const room = new PMREMGenerator(r);
    this.scene.environment = room.fromScene(new RoomEnvironment(), 0.04).texture;
    this.scene.environmentIntensity = 0.42;
    room.dispose();

    const key = new DirectionalLight("#fff1de", 2.5);
    key.position.set(-3.2, 7, 6.5);
    key.target.position.set(0, 1.8, 0);
    key.castShadow = true;
    key.shadow.mapSize.setScalar(isPhone ? 512 : 1024);
    key.shadow.radius = 6;
    key.shadow.bias = -0.0006;
    key.shadow.normalBias = 0.035;
    Object.assign(key.shadow.camera, { left: -2.6, right: 2.6, top: 3.4, bottom: -2.8, near: 2, far: 16 });
    const edge = new DirectionalLight("#bcd6ff", 2.6);
    edge.position.set(4, 4.5, -5);
    this.scene.add(key, key.target, edge);

    this.rig = using(pieces, BUILD[who]);
    this.rig.head.position.y = 1.72;
    this.figure.add(this.rig.body, this.rig.head, ...this.rig.arms, ...(this.rig.tail ? [this.rig.tail] : []));
    this.scene.add(this.figure, this.floor());
    this.size = new ResizeObserver(() => { this.fit(); if (this.still || !this.frame) this.draw(0); });
    this.size.observe(canvas);
    this.fit();
  }

  /** Sombra de contacto: un degradado bajo los pies. */
  private floor(): Mesh {
    const c = document.createElement("canvas");
    c.width = c.height = 128;
    const g = c.getContext("2d")!, fade = g.createRadialGradient(64, 64, 4, 64, 64, 64);
    fade.addColorStop(0, "rgba(0,0,0,.55)");
    fade.addColorStop(0.45, "rgba(0,0,0,.28)");
    fade.addColorStop(1, "rgba(0,0,0,0)");
    g.fillStyle = fade;
    g.fillRect(0, 0, 128, 128);
    const m = new Mesh(new PlaneGeometry(3.3, 2), new MeshBasicMaterial({ map: new CanvasTexture(c), transparent: true, depthWrite: false, color: new Color(0) }));
    m.rotation.x = -Math.PI / 2;
    m.position.set(0.05, 0.004, 0.05);
    return m;
  }

  private fit(): void {
    const w = this.canvas.clientWidth || 300, h = this.canvas.clientHeight || 300;
    this.renderer.setPixelRatio(isPhone ? Math.min(devicePixelRatio, SHARP[Math.min(this.tier, SHARP.length - 1)]) : Math.min(2, Math.max(1.5, devicePixelRatio)));
    this.renderer.setSize(w, h, false);
    this.camera.aspect = w / h;
    // El personaje entero cabe siempre, sea la ventana ancha o estrecha.
    const tall = 4.95, wide = 3.6;
    const distance = Math.max(tall, wide / this.camera.aspect) / 2 / Math.tan((this.camera.fov * Math.PI) / 360);
    this.camera.position.set(0, 2.75, distance);
    this.camera.lookAt(0, 2.19, 0);
    this.camera.updateProjectionMatrix();
  }

  /** Hacia dónde mirar: de -1 a 1. */
  look(x: number, y: number): void {
    this.gaze.toX = x;
    this.gaze.toY = y;
    this.glance = 4;
    this.awake = performance.now();
    if (this.still) this.draw(0);
  }

  start(): void {
    const loop = (now: number) => {
      this.frame = requestAnimationFrame(loop);
      const busy = this.phase !== "idle" && this.phase !== "waiting";
      if (isPhone) this.watch(now);
      // Si no se ve, no se dibuja nada; en reposo, el ordenador dibuja la mitad de las veces.
      if (document.hidden || !this.canvas.clientWidth || now - this.last < (isPhone ? this.rest(now, busy) : busy ? 15 : 31)) return;
      const dt = Math.min(0.1, (now - this.last) / 1000);
      this.last = now;
      this.step(dt);
      if (isPhone) {
        // La sombra apenas cambia entre dos fotogramas: se calcula uno sí y otro no.
        this.renderer.shadowMap.autoUpdate = false;
        this.renderer.shadowMap.needsUpdate = this.count++ % (this.tier > 1 ? 4 : 2) === 0;
      }
      this.draw(now / 1000);
    };
    if (this.still) this.settle();
    else this.frame = requestAnimationFrame(loop);
  }

  /** Milisegundos mínimos entre dos dibujos del teléfono. Van con holgura para caer siempre en un refresco exacto. */
  private rest(now: number, busy: boolean): number {
    if (this.tier >= SHARP.length) return 28; // ni en lo más ligero llega: mejor 30 regulares que 45 a saltos
    return !busy && now - this.awake > REST ? 28 : 10;
  }

  /** Mira si la pantalla va a su ritmo y, si se le escapan fotogramas, baja la calidad un escalón. */
  private watch(now: number): void {
    const gap = now - this.beat;
    this.beat = now;
    if (gap > 250 || now - this.born < 1500) return void (this.pace = []); // recién abierta o vuelta de segundo plano
    if (this.pace.push(gap) < 60) return;
    const late = this.pace.filter((g) => g > 22).length;
    this.pace = [];
    if (late < 12 || this.tier >= SHARP.length) return;
    this.tier++;
    if (this.tier < SHARP.length) this.fit();
  }

  set(phase: Phase): void {
    this.phase = phase;
    this.awake = performance.now();
    if (this.still) this.settle();
  }

  /** Coloca la postura final sin animar. */
  settle(open = 0): void {
    this.pose = structuredClone(POSES[this.phase]);
    this.open = open;
    this.heard = open;
    const g = this.pose.gaze;
    if (g) [this.gaze.x, this.gaze.y] = g;
    this.draw(0);
  }

  private step(dt: number): void {
    const goal = POSES[this.phase], p = this.pose, k = 1 - Math.exp(-dt * 9);
    const near = (a: number, b: number) => a + (b - a) * k;
    p.nod = near(p.nod, goal.nod);
    p.tilt = near(p.tilt, goal.tilt);
    p.turn = near(p.turn, goal.turn);
    for (const side of ["left", "right"] as const) for (let i = 0; i < 3; i++) p[side][i] = near(p[side][i], goal[side][i]);

    const said = this.phase === "speaking" ? level.value : 0;
    const heard = this.phase === "listening" || this.phase === "waiting" ? level.value : 0;
    this.open += (Math.min(1, said * 1.7) - this.open) * (1 - Math.exp(-dt * 26));
    this.heard += (Math.max(said, heard, this.phase === "listening" ? 0.12 : 0) - this.heard) * (1 - Math.exp(-dt * 14));

    this.blink -= dt;
    if (this.blink < -0.17) this.blink = 1.8 + Math.random() * 3.6;
    const wink = this.blink < 0 ? Math.sin((-this.blink / 0.17) * Math.PI) : 0;
    p.shut += (Math.max(goal.shut, wink) - p.shut) * (1 - Math.exp(-dt * (wink ? 60 : 12)));

    // Si nadie mueve el ratón, mira alrededor por su cuenta.
    this.glance -= dt;
    if (this.glance < 0) {
      this.glance = 2 + Math.random() * 4;
      const away = Math.random() < 0.45;
      this.gaze.toX = away ? Math.random() * 1.2 - 0.6 : 0;
      this.gaze.toY = away ? Math.random() * 0.5 - 0.2 : 0;
    }
    const [gx, gy] = goal.gaze ?? [this.gaze.toX, this.gaze.toY];
    this.gaze.x = near(this.gaze.x, gx);
    this.gaze.y = near(this.gaze.y, gy);
  }

  draw(t: number): void {
    const { rig, pose: p, gaze } = this;
    const talk = this.phase === "speaking" ? 1 : 0;
    const breath = Math.sin(t * 1.7);
    rig.body.scale.set(1 - breath * 0.006, 1 + breath * 0.012, 1 + breath * 0.01);
    rig.head.position.y = 1.72 + breath * 0.018 + this.open * 0.02;
    rig.head.rotation.set(p.nod - gaze.y * 0.1 - this.open * 0.05 + Math.sin(t * 3.1) * 0.025 * talk, p.turn + gaze.x * 0.22 + Math.sin(t * 1.3) * 0.05 * talk, p.tilt + Math.sin(t * 0.9) * 0.012 + Math.sin(t * 2.2) * 0.03 * talk);
    rig.arms.forEach((a, i) => {
      const [x, y, z] = i ? p.right : p.left, s = i ? 1 : -1;
      a.rotation.set(x + Math.sin(t * 2.6 + i * 1.9) * 0.16 * talk, y, z + s * (breath * 0.02 + Math.sin(t * 2.1 + i * 2.4) * 0.12 * talk));
      a.position.y = 1.42 + breath * 0.012;
    });
    if (rig.tail) rig.tail.rotation.set(0, Math.sin(t * (talk ? 3.4 : 1.4)) * 0.12, Math.sin(t * (talk ? 3.4 : 1.4) + 0.6) * 0.06);
    rig.eyes.forEach((e) => { e.look(gaze.x, gaze.y); e.lid(p.shut); });
    rig.mouth(this.open, t);
    rig.react?.(this.heard, t);
    this.renderer.render(this.scene, this.camera);
  }

  dispose(): void {
    cancelAnimationFrame(this.frame);
    this.size.disconnect();
    this.scene.traverse((o) => {
      const m = o as Mesh;
      (m.geometry as BufferGeometry | undefined)?.dispose();
      for (const x of [m.material].flat() as (Material & { map?: Texture })[]) { x?.map?.dispose(); x?.dispose(); }
    });
    this.scene.environment?.dispose();
    this.renderer.dispose();
  }
}
