export const rooms = {
  overview: {
    kicker: "Founder Console",
    title: "Tổng quan hồ sơ",
    intro: "Theo dõi tình trạng hồ sơ, khuyến nghị và hành động cần Founder quyết định.",
  },
  input: {
    kicker: "Input Data",
    title: "Input Data",
    intro: "Tải tài liệu, xem thông tin đã trích xuất và xác nhận hồ sơ trước khi chạy Agent.",
  },
  agents: {
    kicker: "Agent Workflow",
    title: "Agent Workflow",
    intro: "Theo dõi pipeline, hoạt động có thể kiểm chứng và handoff giữa các Agent.",
  },
  governance: {
    kicker: "Quy tắc & Đối tác",
    title: "Governance Rules",
    intro: "Xem, kiểm tra và công bố phiên bản quy tắc áp dụng cho các phiên chạy tiếp theo.",
  },
  partners: {
    kicker: "Quy tắc & Đối tác",
    title: "Financial Partners",
    intro: "Đối chiếu danh mục sản phẩm tài chính read-only từ Team Pack đang hoạt động.",
  },
  audit: {
    kicker: "Nhật ký",
    title: "Audit Log",
    intro: "Truy vết hành động quản trị và vòng đời hồ sơ xuyên case, run và cấu hình.",
  },
  docs: {
    kicker: "Tài liệu sản phẩm",
    title: "Tài liệu",
    intro: "Kiến trúc, kiểm soát dữ liệu và mô hình ra quyết định của OPC Agentic MIS.",
  },
};

const initialRoom = window.location.hash.replace(/^#\/?/, "").split("?")[0];
let currentRoom = rooms[initialRoom] ? initialRoom : "overview";
let onRoomChangeCallback = null;

export function getCurrentRoom() {
  return currentRoom;
}

export function setCurrentRoom(roomName) {
  if (rooms[roomName]) {
    currentRoom = roomName;
    if (window.location.hash !== `#${roomName}`) window.history.replaceState(null, "", `#${roomName}`);
    if (typeof onRoomChangeCallback === "function") {
      onRoomChangeCallback(roomName);
    }
  }
}

export function onRoomChange(callback) {
  onRoomChangeCallback = callback;
}

// Keep browser back/forward and direct hash edits aligned with the same
// singleton used by every controller. Programmatic navigation uses
// replaceState above, so this only handles user-driven history changes.
window.addEventListener("hashchange", () => {
  const roomName = window.location.hash.replace(/^#\/?/, "").split("?")[0];
  if (!rooms[roomName]) return;
  currentRoom = roomName;
  if (typeof onRoomChangeCallback === "function") {
    onRoomChangeCallback(roomName);
  }
});
