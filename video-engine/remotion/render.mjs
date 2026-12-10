import { execFileSync } from "node:child_process";
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import { renderMedia, selectComposition } from "@remotion/renderer";
import { validateRenderedMp4 } from "../ffmpeg/validate_mp4.mjs";

function generateSyntheticAssets(workDir) {
  fs.mkdirSync(workDir, { recursive: true });
  const scenes = [
    { name: "scene_1.png", color: "#1E293B" },
    { name: "scene_2.png", color: "#312E81" },
    { name: "scene_3.png", color: "#064E3B" },
  ];
  for (const scene of scenes) {
    execFileSync("ffmpeg", [
      "-y", "-f", "lavfi", "-i", `color=c=${scene.color}:s=1080x1920:d=1`,
      "-vf", "drawbox=x=120:y=420:w=840:h=900:color=white@0.12:t=fill",
      "-frames:v", "1", path.join(workDir, scene.name),
    ]);
  }
  execFileSync("ffmpeg", [
    "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=9",
    "-af", "volume=0.25,afade=t=in:st=0:d=0.3,afade=t=out:st=8.4:d=0.6",
    path.join(workDir, "bgm_test.wav"),
  ]);
  return workDir;
}

function startStaticAssetServer(rootDir) {
  return new Promise((resolve) => {
    const resolvedRoot = path.resolve(rootDir);
    const server = http.createServer((req, res) => {
      const cleanPath = decodeURIComponent((req.url || "/").split("?")[0]).replace(/^\/+/, "");
      const target = path.resolve(resolvedRoot, cleanPath);
      if (!target.startsWith(resolvedRoot) || !fs.existsSync(target) || fs.statSync(target).isDirectory()) {
        res.statusCode = 404;
        res.end("Not found");
        return;
      }
      fs.createReadStream(target).pipe(res);
    });
    server.listen(0, "127.0.0.1", () => {
      const addr = server.address();
      resolve({ server, baseUrl: `http://127.0.0.1:${addr.port}` });
    });
  });
}

function rewriteLocalUrls(props, storageRoot, baseUrl) {
  const toUrl = (val) => {
    if (!val || val.startsWith("http://") || val.startsWith("https://")) return val;
    if (val.startsWith("/storage/")) {
      return `${baseUrl}/${val.slice("/storage/".length)}`;
    }
    const rel = path.relative(path.resolve(storageRoot), path.resolve(val)).replace(/\\/g, "/");
    return `${baseUrl}/${rel}`;
  };

  return {
    ...props,
    audioUrl: toUrl(props.audioUrl),
    scenes: (props.scenes || []).map((s) => ({
      ...s,
      imageUrl: toUrl(s.imageUrl),
      videoUrl: toUrl(s.videoUrl),
    })),
  };
}

function resolveBrowserExecutable() {
  const candidates = [
    process.env.PUPPETEER_EXECUTABLE_PATH,
    "/usr/bin/chromium",
    "/usr/bin/google-chrome",
  ].filter(Boolean);
  for (const p of candidates) {
    if (fs.existsSync(p)) return p;
  }
  return undefined;
}

async function main() {
  const isSmokeTest = process.argv.includes("--test");
  const compIdx = process.argv.indexOf("--comp");
  const compId = compIdx !== -1 && process.argv[compIdx + 1] ? process.argv[compIdx + 1] : "TikTokVertical9x16";

  const storageRoot = process.env.STORAGE_ROOT || "/storage";
  const outputDir = path.join(storageRoot, "renders");
  fs.mkdirSync(outputDir, { recursive: true });

  const workDir = path.join(storageRoot, "work_remotion_render");
  fs.mkdirSync(workDir, { recursive: true });

  let inputProps;
  let finalMp4Path;
  let assetServer = null;

  try {
    if (isSmokeTest) {
      generateSyntheticAssets(workDir);
      assetServer = await startStaticAssetServer(workDir);
      inputProps = {
        templateId: "CuteFunnyMoment",
        hookText: "Phase 2 Remotion Studio Test",
        niche: "animals",
        scenes: [
          { sceneId: "s1", imageUrl: `${assetServer.baseUrl}/scene_1.png`, durationSec: 3, motionPreset: "zoom_in" },
          { sceneId: "s2", imageUrl: `${assetServer.baseUrl}/scene_2.png`, durationSec: 3, motionPreset: "pan_left" },
          { sceneId: "s3", imageUrl: `${assetServer.baseUrl}/scene_3.png`, durationSec: 3, motionPreset: "zoom_out" },
        ],
        subtitles: [
          { text: "Studio captions popping.", startSec: 0.3, endSec: 2.8 },
          { text: "Remotion Spring Motion", startSec: 3.1, endSec: 5.8 },
          { text: "1080x1920 Verified!", startSec: 6.1, endSec: 8.7 },
        ],
        audioUrl: `${assetServer.baseUrl}/bgm_test.wav`,
        showSafeZones: false,
      };
      finalMp4Path = path.join(outputDir, "phase2_smoke_test.mp4");
    } else {
      const propsArgIdx = process.argv.indexOf("--props");
      if (propsArgIdx === -1 || !process.argv[propsArgIdx + 1]) {
        throw new Error("Pass --test or --props <path-to-json>");
      }
      const outArgIdx = process.argv.indexOf("--out");
      const rawPropsPath = process.argv[propsArgIdx + 1].startsWith("/storage/")
        ? path.join(storageRoot, process.argv[propsArgIdx + 1].slice("/storage/".length))
        : process.argv[propsArgIdx + 1];

      const rawProps = JSON.parse(fs.readFileSync(rawPropsPath, "utf-8"));
      assetServer = await startStaticAssetServer(storageRoot);
      inputProps = rewriteLocalUrls(rawProps, storageRoot, assetServer.baseUrl);
      finalMp4Path = outArgIdx !== -1 && process.argv[outArgIdx + 1]
        ? (process.argv[outArgIdx + 1].startsWith("/storage/")
            ? path.join(storageRoot, process.argv[outArgIdx + 1].slice("/storage/".length))
            : process.argv[outArgIdx + 1])
        : path.join(outputDir, `${Date.now()}_render.mp4`);
    }

    fs.mkdirSync(path.dirname(finalMp4Path), { recursive: true });
    const rawMp4Path = path.join(workDir, `raw_${Date.now()}.mp4`);
    const serveUrl = path.resolve("./build");
    const browserExecutable = resolveBrowserExecutable();

    const composition = await selectComposition({
      serveUrl,
      id: compId,
      inputProps,
      browserExecutable,
    });

    await renderMedia({
      composition,
      serveUrl,
      codec: "h264",
      outputLocation: rawMp4Path,
      inputProps,
      browserExecutable,
      concurrency: 2,
    });

    execFileSync("ffmpeg", [
      "-y", "-i", rawMp4Path,
      "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "medium", "-crf", "18",
      "-c:a", "aac", "-b:a", "192k", "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
      "-movflags", "+faststart", finalMp4Path,
    ]);

    const validationReport = validateRenderedMp4(finalMp4Path);
    console.log(JSON.stringify({ status: "ok", engine: "remotion_studio", output: finalMp4Path, validation: validationReport }, null, 2));
  } finally {
    if (assetServer) assetServer.server.close();
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});