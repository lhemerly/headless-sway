use std::error::Error;
use wayland_client::{
    Connection, Dispatch, delegate_noop,
    globals::{GlobalListContents, registry_queue_init},
    protocol::{
        wl_output::WlOutput, wl_pointer::ButtonState, wl_registry::WlRegistry, wl_seat::WlSeat,
    },
};
use wayland_protocols_wlr::virtual_pointer::v1::client::{
    zwlr_virtual_pointer_manager_v1::ZwlrVirtualPointerManagerV1,
    zwlr_virtual_pointer_v1::ZwlrVirtualPointerV1,
};
struct State;
impl Dispatch<WlRegistry, GlobalListContents> for State {
    fn event(
        _: &mut Self,
        _: &WlRegistry,
        _: wayland_client::protocol::wl_registry::Event,
        _: &GlobalListContents,
        _: &Connection,
        _: &wayland_client::QueueHandle<Self>,
    ) {
    }
}
delegate_noop!(State: ignore ZwlrVirtualPointerManagerV1);
delegate_noop!(State: ignore ZwlrVirtualPointerV1);
delegate_noop!(State: ignore WlSeat);
delegate_noop!(State: ignore WlOutput);
fn main() -> Result<(), Box<dyn Error>> {
    let args: Vec<u32> = std::env::args()
        .skip(1)
        .map(|x| x.parse())
        .collect::<Result<_, _>>()?;
    let [x, y, w, h] = <[u32; 4]>::try_from(args).map_err(|_| "expected X Y WIDTH HEIGHT")?;
    let runtime = std::env::var("XDG_RUNTIME_DIR")?;
    let workspace = std::env::current_dir()?.join("runtime");
    if workspace.canonicalize()? != std::path::Path::new(&runtime).canonicalize()?
        || x >= w
        || y >= h
    {
        return Err(
            "only the dedicated Sway lab runtime and valid coordinates are accepted".into(),
        );
    }
    let conn = Connection::connect_to_env()?;
    let (globals, mut queue) = registry_queue_init::<State>(&conn)?;
    let qh = queue.handle();
    let manager: ZwlrVirtualPointerManagerV1 = globals.bind(&qh, 2..=2, ())?;
    let output_global = globals
        .contents()
        .clone_list()
        .into_iter()
        .find(|g| g.interface == "wl_output")
        .ok_or("no virtual output advertised")?;
    let output: WlOutput = globals.registry().bind(output_global.name, 1, &qh, ());
    let seat: WlSeat = globals.bind(&qh, 1..=1, ())?;
    let p = manager.create_virtual_pointer_with_output(Some(&seat), Some(&output), &qh, ());
    let delay = || std::thread::sleep(std::time::Duration::from_millis(100));
    let timestamp = || {
        let mut ts = libc::timespec {
            tv_sec: 0,
            tv_nsec: 0,
        };
        // Linux CLOCK_MONOTONIC, matching Wayland input timestamps.
        unsafe {
            libc::clock_gettime(libc::CLOCK_MONOTONIC, &mut ts);
        }
        (ts.tv_sec as u64 * 1_000 + ts.tv_nsec as u64 / 1_000_000) as u32
    };
    queue.roundtrip(&mut State)?;
    delay();
    p.motion_absolute(timestamp(), x, y, w, h);
    p.frame();
    queue.roundtrip(&mut State)?;
    delay();
    p.button(timestamp(), 272, ButtonState::Pressed);
    p.frame();
    queue.roundtrip(&mut State)?;
    delay();
    p.button(timestamp(), 272, ButtonState::Released);
    p.frame();
    queue.roundtrip(&mut State)?;
    delay();
    Ok(())
}
