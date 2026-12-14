// SPDX-License-Identifier: GPL-3.0-only
use std::env;
use std::fs;
use std::path::PathBuf;
use std::process::Command;

fn run(command: &mut Command) {
    let result = command.status().expect("CMake >= 3.28 is required");
    assert!(result.success(), "CMake failed: {command:?}");
}

fn main() {
    println!("cargo:rerun-if-env-changed=MACROSIP_PJ_PREFIX");
    println!("cargo:rerun-if-changed=CMakeLists.txt");
    println!("cargo:rerun-if-changed=native");
    println!("cargo:rerun-if-changed=../../cmake/pj-profile.cmake");
    let target = env::var("TARGET").unwrap();
    let host = env::var("HOST").unwrap();
    assert_eq!(
        host, target,
        "Use a native Linux x64 or Windows MSVC x64 build"
    );
    let windows = target == "x86_64-pc-windows-msvc";
    assert!(
        windows || target == "x86_64-unknown-linux-gnu",
        "Unsupported target: {target}"
    );
    let crate_root = PathBuf::from(env::var_os("CARGO_MANIFEST_DIR").unwrap());
    let prefix = env::var_os("MACROSIP_PJ_PREFIX")
        .map(PathBuf::from)
        .unwrap_or_else(|| crate_root.join("../../.build/pj-install"));
    let prefix = std::path::absolute(prefix).expect("absolute PJPROJECT prefix");
    assert!(
        prefix.join("macrosip-pj.json").is_file(),
        "PJPROJECT 2.18 missing. Run scripts/fetch-pj.py and cmake/build-pj.py, or set MACROSIP_PJ_PREFIX"
    );
    println!("cargo:rerun-if-changed={}", prefix.display());
    let output = PathBuf::from(env::var_os("OUT_DIR").unwrap());
    let build = output.join("cmake");
    let stage = output.join("stage");
    let mut configure = Command::new("cmake");
    configure
        .args(["--fresh", "-S", ".", "-B"])
        .arg(&build)
        .arg(format!("-DMACROSIP_PJ_PREFIX={}", prefix.display()))
        .arg(format!("-DCMAKE_INSTALL_PREFIX={}", stage.display()))
        .arg("-DCMAKE_BUILD_TYPE=Release");
    if windows {
        configure.args(["-G", "Visual Studio 17 2022", "-A", "x64"]);
    }
    run(&mut configure);
    run(Command::new("cmake")
        .arg("--build")
        .arg(&build)
        .args(["--config", "Release"]));
    run(Command::new("cmake")
        .arg("--install")
        .arg(&build)
        .args(["--config", "Release"]));

    let link_dir = stage.join("lib");
    println!("cargo:rustc-link-search=native={}", link_dir.display());
    println!("cargo:rustc-link-lib=dylib=macrosip_native");
    let filename = if windows {
        "macrosip_native.dll"
    } else {
        "libmacrosip_native.so"
    };
    // Cargo places OUT_DIR under <profile>/build/<package-hash>/out, also
    // when using CARGO_TARGET_DIR. Ship the adapter next to the executable
    // for direct launches; Cargo run/test supplies link_dir to the loader.
    let profile = output.ancestors().nth(3).expect("Cargo profile directory");
    let destination = profile.join(filename);
    let source = link_dir.join(filename);
    // Keep an existing DLL mapped by a concurrent test untouched on rebuild
    // if the bits did not change.
    if fs::read(&destination).ok() != Some(fs::read(&source).expect("read native adapter")) {
        let temp = profile.join(format!("{filename}.{}.tmp", std::process::id()));
        fs::copy(&source, &temp).expect("stage native adapter");
        fs::rename(&temp, destination)
            .expect("install native adapter next to executable (close running CLI on Windows)");
    }
}
