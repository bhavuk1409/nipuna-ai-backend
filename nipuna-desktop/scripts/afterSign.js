const { execFileSync } = require("child_process");
const fs = require("fs");
const path = require("path");

function removeDsStore(dir) {
  if (!fs.existsSync(dir)) return;
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      removeDsStore(full);
    } else if (entry.name === ".DS_Store") {
      fs.unlinkSync(full);
    }
  }
}

exports.default = async function afterSign(context) {
  if (context.electronPlatformName !== "darwin") return;

  const appPath = path.join(
    context.appOutDir,
    `${context.packager.appInfo.productFilename}.app`
  );
  if (!fs.existsSync(appPath)) return;

  removeDsStore(appPath);

  // If no Apple Developer ID certificate is configured, apply a clean ad-hoc signature
  // so the bundle remains structurally valid for local / Homebrew --no-quarantine use.
  if (!process.env.CSC_LINK && !process.env.CSC_NAME) {
    console.log(`[afterSign] Ad-hoc signing ${appPath}`);
    execFileSync("codesign", ["--force", "--deep", "--sign", "-", appPath], {
      stdio: "inherit",
    });
  }
};
