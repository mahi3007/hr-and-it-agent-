import React, { useEffect, useRef } from 'react';
import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { MeshoptDecoder } from 'three/examples/jsm/libs/meshopt_decoder.module.js';

export interface RobotPose {
  x: number;
  y: number;
  scale: number;
  rotY: number;
}

interface AllyRobotCanvasProps {
  pose: RobotPose;
  shy?: boolean;
  onScrollPose?: (t: number) => RobotPose | null;
  className?: string;
}

/**
 * Loads the user's real rigged 3D robot model (`ally-robot.glb`, Meshopt compressed)
 * using Three.js GLTFLoader + MeshoptDecoder, with studio PMREM lighting, smooth
 * pointer tracking, idle float, embedded animation mixer, and password-field shy mode.
 */
export const AllyRobotCanvas: React.FC<AllyRobotCanvasProps> = ({
  pose,
  shy = false,
  onScrollPose,
  className = '',
}) => {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const poseRef = useRef<RobotPose>(pose);
  const shyRef = useRef<boolean>(shy);
  const scrollCbRef = useRef(onScrollPose);

  poseRef.current = pose;
  shyRef.current = shy;
  scrollCbRef.current = onScrollPose;

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;

    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    let disposed = false;
    let rafId = 0;

    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({
        canvas,
        antialias: true,
        alpha: true,
        powerPreference: 'default',
      });
    } catch {
      return;
    }

    const onContextLost = (e: Event) => {
      e.preventDefault();
      cancelAnimationFrame(rafId);
    };
    canvas.addEventListener('webglcontextlost', onContextLost, false);

    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.5));
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.15;
    renderer.outputColorSpace = THREE.SRGBColorSpace;

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(35, 1, 0.1, 60);
    camera.position.set(0, 0.1, 8.8);

    // Bright softbox PMREM studio environment (matching ally-robot-site.html)
    const envScene = new THREE.Scene();
    envScene.add(
      new THREE.Mesh(
        new THREE.SphereGeometry(20, 20, 14),
        new THREE.MeshBasicMaterial({ color: 0xd8d6f6, side: THREE.BackSide }),
      ),
    );
    [
      [0, 9, 2, 14, 0.5, 6, 4.5],
      [-10, 2, 4, 0.5, 8, 8, 3],
      [10, -1, 5, 0.5, 9, 6, 3],
      [0, -8, 0, 12, 0.4, 8, 1.8],
    ].forEach(([x, y, z, w, h, d, s]) => {
      const m = new THREE.MeshBasicMaterial({ color: 0xffffff });
      m.color.setScalar(s);
      const box = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), m);
      box.position.set(x, y, z);
      envScene.add(box);
    });
    const pmrem = new THREE.PMREMGenerator(renderer);
    const envTarget = pmrem.fromScene(envScene, 0.02);
    scene.environment = envTarget.texture;
    envScene.traverse((obj) => {
      const mesh = obj as THREE.Mesh;
      if (mesh.isMesh) {
        mesh.geometry?.dispose();
        (mesh.material as THREE.Material)?.dispose();
      }
    });

    const hemi = new THREE.HemisphereLight(0xffffff, 0xc7c3f0, 1.1);
    scene.add(hemi);
    const key = new THREE.DirectionalLight(0xffffff, 1.5);
    key.position.set(3.5, 5.5, 6.5);
    scene.add(key);
    const rimPink = new THREE.DirectionalLight(0xe5389e, 0.45);
    rimPink.position.set(-5, 2, -4);
    scene.add(rimPink);
    const rimMint = new THREE.DirectionalLight(0x5df5a8, 0.35);
    rimMint.position.set(5, -2, -3);
    scene.add(rimMint);

    // Parent rig for smooth transforms
    const root = new THREE.Group();
    scene.add(root);

    let mixer: THREE.AnimationMixer | null = null;
    const clock = new THREE.Clock();

    // Load the user's real Meshopt-compressed rigged GLB model!
    const loader = new GLTFLoader();
    loader.setMeshoptDecoder(MeshoptDecoder);
    loader.load(
      '/models/ally-robot.glb',
      (gltf) => {
        if (disposed) return;
        const model = gltf.scene;
        // Auto-normalize height to ~3.2 world units and center vertically
        const box = new THREE.Box3().setFromObject(model);
        const size = new THREE.Vector3();
        const center = new THREE.Vector3();
        box.getSize(size);
        box.getCenter(center);
        const maxDim = Math.max(size.x, size.y, size.z) || 1;
        const normScale = 3.65 / maxDim;
        model.scale.setScalar(normScale);
        model.position.set(-center.x * normScale, -center.y * normScale, -center.z * normScale);
        // Model faces +X in source GLB; rotate -90 deg so its visor faces the camera (+Z)
        model.rotation.y = -Math.PI / 2;
        model.traverse((obj) => {
          if ((obj as THREE.Mesh).isMesh) {
            const mesh = obj as THREE.Mesh;
            mesh.castShadow = false;
            mesh.receiveShadow = false;
            if (mesh.material && 'envMapIntensity' in mesh.material) {
              (mesh.material as THREE.MeshStandardMaterial).envMapIntensity = 1.1;
            }
          }
        });
        root.add(model);

        if (gltf.animations && gltf.animations.length > 0) {
          mixer = new THREE.AnimationMixer(model);
          const action = mixer.clipAction(gltf.animations[0]);
          action.play();
        }
      },
      undefined,
      (err) => {
        console.warn('GLB load fallback triggered:', err);
      },
    );

    const resize = () => {
      const w = canvas.clientWidth || window.innerWidth;
      const h = canvas.clientHeight || window.innerHeight;
      renderer.setSize(w, h, false);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
    };
    resize();
    window.addEventListener('resize', resize);

    let mx = 0;
    let my = 0;
    let cx = 0;
    let cy = 0;
    let sy = window.scrollY || 0;
    const onPointerMove = (e: PointerEvent) => {
      mx = e.clientX / window.innerWidth - 0.5;
      my = e.clientY / window.innerHeight - 0.5;
    };
    window.addEventListener('pointermove', onPointerMove, { passive: true });

    const state = {
      x: poseRef.current.x,
      y: poseRef.current.y,
      scale: 0.01,
      rotY: poseRef.current.rotY,
      shyTilt: 0,
    };

    const tStart = performance.now();
    const tick = (now: number) => {
      if (disposed) return;
      const dt = Math.min(clock.getDelta(), 0.05);
      const t = (now - tStart) / 1000;
      const mob = window.innerWidth < 900;
      sy += (window.scrollY - sy) * (reduced ? 1 : 0.1);
      const target = scrollCbRef.current?.(t) ?? poseRef.current;

      const lerpF = reduced ? 1 : 0.075;
      const tx = target.x * (mob ? 0.2 : 1);
      const ty = target.y;
      const ts = target.scale * (mob ? 0.75 : 1);
      const tr = target.rotY;

      state.x += (tx - state.x) * lerpF;
      state.y += (ty - state.y) * lerpF;
      state.scale += (ts - state.scale) * lerpF;
      state.rotY += (tr - state.rotY) * lerpF;
      state.shyTilt += ((shyRef.current ? 1 : 0) - state.shyTilt) * 0.1;

      cx += (mx - cx) * 0.06;
      cy += (my - cy) * 0.06;

      // Exact ally-robot-site.html elastic ease-out-back intro bounce + 360 spin!
      const k = Math.min(1, t / 1.7);
      const ib = reduced ? 1 : 1 + 2.7 * Math.pow(k - 1, 3) + 1.7 * Math.pow(k - 1, 2);

      root.position.set(state.x, state.y + (reduced ? 0 : Math.sin(t * 1.5) * 0.09), 0);
      root.scale.setScalar(Math.max(0.001, state.scale * ib));
      root.rotation.y =
        state.rotY +
        (reduced ? 0 : (1 - k) * Math.PI * 2) +
        (reduced ? 0 : Math.sin(sy * 0.003) * 0.3) +
        cx * 0.55 +
        state.shyTilt * 1.05;
      root.rotation.x = cy * 0.25 + state.shyTilt * 0.12;
      root.rotation.z = reduced ? 0 : Math.sin(t * 1.1) * 0.03;

      if (mixer && !reduced) mixer.update(dt);
      renderer.render(scene, camera);
      rafId = requestAnimationFrame(tick);
    };
    rafId = requestAnimationFrame(tick);

    return () => {
      disposed = true;
      cancelAnimationFrame(rafId);
      canvas.removeEventListener('webglcontextlost', onContextLost, false);
      window.removeEventListener('resize', resize);
      window.removeEventListener('pointermove', onPointerMove);
      root.traverse((obj) => {
        const mesh = obj as THREE.Mesh;
        if (mesh.isMesh) {
          mesh.geometry?.dispose();
          const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
          mats.forEach((mat) => {
            if (!mat) return;
            const std = mat as THREE.MeshStandardMaterial;
            std.map?.dispose();
            std.normalMap?.dispose();
            std.roughnessMap?.dispose();
            std.metalnessMap?.dispose();
            std.emissiveMap?.dispose();
            mat.dispose();
          });
        }
      });
      envTarget.dispose();
      pmrem.dispose();
      renderer.dispose();
    };
  }, []);

  return (
    <canvas
      ref={canvasRef}
      aria-hidden="true"
      className={`fixed inset-0 w-full h-full pointer-events-none z-[10] ${className}`}
    />
  );
};
