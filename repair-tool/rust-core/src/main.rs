//! 仅本地调试/冒烟用：cargo run --features cli -- <exe> <ip>
//! 发布给用户的是 cdylib/staticlib，不编译这个入口。

use eos_core::make_repair;

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 3 {
        eprintln!("usage: eos_core_cli <target.exe> <ipv4>");
        std::process::exit(64);
    }
    match make_repair(&args[1], &args[2]) {
        Ok(r) => {
            println!("OK code=0 private_warn={} ip={}", r.is_private as u8, r.ip_clean);
            println!("OUT {}", r.out_path.display());
        }
        Err(e) => {
            let c = e.code();
            eprintln!("ERR code={} kind={:?}", c, e);
            std::process::exit(c);
        }
    }
}
