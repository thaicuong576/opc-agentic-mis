import fs from "node:fs/promises";
import path from "node:path";
import process from "node:process";
import { SpreadsheetFile, Workbook } from "@oai/artifact-tool";

const outputRoot = process.argv[2];
const qaRoot = process.argv[3];

if (!outputRoot || !qaRoot) {
  throw new Error("Usage: node build_business_opportunity_workbooks.mjs <output-root> <qa-root>");
}

const palette = {
  teal: "#0B5B5A",
  tealLight: "#E8F3F1",
  ink: "#1E2929",
  muted: "#5F6B6B",
  line: "#D9E1DF",
  amber: "#B86B00",
  amberLight: "#FFF3DE",
  red: "#B42318",
  redLight: "#FDECEC",
  white: "#FFFFFF",
};

function titleBlock(sheet, title, subtitle, width) {
  sheet.showGridLines = false;
  sheet.getRange(`A1:${width}1`).merge();
  sheet.getRange("A1").values = [[title]];
  sheet.getRange("A1").format = {
    fill: palette.teal,
    font: { bold: true, color: palette.white, size: 16 },
    verticalAlignment: "center",
  };
  sheet.getRange(`A2:${width}2`).merge();
  sheet.getRange("A2").values = [[subtitle]];
  sheet.getRange("A2").format = {
    fill: palette.tealLight,
    font: { color: palette.muted, italic: true, size: 10 },
    verticalAlignment: "center",
  };
  sheet.getRange("A1").format.rowHeight = 28;
  sheet.getRange("A2").format.rowHeight = 22;
  sheet.freezePanes.freezeRows(3);
}

function styleHeader(range) {
  range.format = {
    fill: palette.teal,
    font: { bold: true, color: palette.white },
    verticalAlignment: "center",
    wrapText: true,
    borders: { preset: "outside", style: "thin", color: palette.teal },
  };
  range.format.rowHeight = 30;
}

function styleBody(range) {
  range.format = {
    font: { color: palette.ink, size: 10 },
    verticalAlignment: "center",
    wrapText: true,
    borders: {
      insideHorizontal: { style: "thin", color: palette.line },
      bottom: { style: "thin", color: palette.line },
    },
  };
}

function styleTotal(range) {
  range.format = {
    fill: palette.tealLight,
    font: { bold: true, color: palette.teal },
    borders: { preset: "outside", style: "medium", color: palette.teal },
  };
}

function setWidths(sheet, widths) {
  for (const [column, width] of Object.entries(widths)) {
    sheet.getRange(`${column}:${column}`).format.columnWidth = width;
  }
}

async function saveWorkbook(workbook, relativePath, previews) {
  const destination = path.join(outputRoot, relativePath);
  await fs.mkdir(path.dirname(destination), { recursive: true });

  const errorScan = await workbook.inspect({
    kind: "match",
    searchTerm: "#REF!|#DIV/0!|#VALUE!|#NAME\\?|#N/A",
    options: { useRegex: true, maxResults: 100 },
    summary: `Formula error scan for ${relativePath}`,
  });
  if (errorScan.ndjson.includes("#REF!") || errorScan.ndjson.includes("#DIV/0!")) {
    throw new Error(`Formula error found in ${relativePath}: ${errorScan.ndjson}`);
  }

  const output = await SpreadsheetFile.exportXlsx(workbook);
  await output.save(destination);
  // artifact-tool may externalize large inspect output next to the workbook.
  // Keep validation traces out of the raw-document upload folders.
  await fs.rm(`${destination}.inspect.ndjson`, { force: true });

  const previewDir = path.join(qaRoot, relativePath.replace(/\.xlsx$/i, ""));
  await fs.mkdir(previewDir, { recursive: true });
  for (const sheetName of previews) {
    const image = await workbook.render({
      sheetName,
      autoCrop: "all",
      scale: 1.2,
      format: "png",
    });
    await fs.writeFile(
      path.join(previewDir, `${sheetName.replace(/[^a-zA-Z0-9_-]/g, "_")}.png`),
      new Uint8Array(await image.arrayBuffer()),
    );
  }
}

async function buildAnPhuBudget() {
  const workbook = Workbook.create();
  const budget = workbook.worksheets.add("Du toan");
  titleBlock(
    budget,
    "DỰ TOÁN MỞ RỘNG KÊNH BÁN - AN PHÚ",
    "Bản làm việc ngày 09/07/2026 - số liệu chưa phải báo giá chính thức",
    "G",
  );
  budget.getRange("A4:G4").values = [[
    "Hạng mục",
    "Đơn vị",
    "Số lượng",
    "Đơn giá",
    "Thành tiền",
    "Thời điểm chi",
    "Ghi chú",
  ]];
  budget.getRange("A5:G11").values = [
    ["Khảo sát và thiết kế quy trình", "gói", 1, 85000000, null, "Tháng 1", "Khảo sát 4 tỉnh"],
    ["Cấu hình luồng đơn hàng", "gói", 1, 95000000, null, "Tháng 1-2", "Chưa gồm tích hợp đặc thù"],
    ["Hỗ trợ vận hành định kỳ", "tháng", 12, 75000000, null, "Hàng tháng", "Cần rà lại khối lượng cao điểm"],
    ["Đào tạo đầu mối", "lớp", 8, 7500000, null, "Tháng 2-3", "Hai lớp mỗi tỉnh"],
    ["Đi lại và công tác", "gói", 1, 120000000, null, "Theo đợt", "Giả định 24 chuyến"],
    ["Hạ tầng bổ sung", "tháng", 12, 9500000, null, "Hàng tháng", "Ước tính theo 8.000 đơn"],
    ["Dự phòng thay đổi phạm vi", "%", 0.05, null, null, "Khi phát sinh", "Chưa được HTX phê duyệt"],
  ];
  budget.getRange("E5").formulas = [["=C5*D5"]];
  budget.getRange("E5:E10").fillDown();
  budget.getRange("E11").formulas = [["=SUM(E5:E10)*C11"]];
  budget.getRange("A12:D12").merge();
  budget.getRange("A12").values = [["TỔNG DỰ TOÁN"]];
  budget.getRange("E12").formulas = [["=SUM(E5:E11)"]];
  budget.getRange("F12:G12").merge();
  budget.getRange("F12").values = [["Chưa gồm VAT"]];
  styleHeader(budget.getRange("A4:G4"));
  styleBody(budget.getRange("A5:G11"));
  styleTotal(budget.getRange("A12:G12"));
  budget.getRange("C5:C10").format.numberFormat = "#,##0";
  budget.getRange("C11").format.numberFormat = "0%";
  budget.getRange("D5:E12").format.numberFormat = "#,##0 [$₫-vi-VN]";
  setWidths(budget, { A: 28, B: 11, C: 10, D: 16, E: 17, F: 16, G: 30 });

  const cash = workbook.worksheets.add("Nhu cau dong tien");
  titleBlock(cash, "NHU CẦU DÒNG TIỀN SƠ BỘ", "Giả định nội bộ của đơn vị đề xuất, chưa đối chiếu lịch thanh toán hợp đồng", "F");
  cash.getRange("A4:F4").values = [["Tháng", "Chi phí nhân sự", "Hạ tầng", "Đi lại", "Tổng chi", "Thu dự kiến"]];
  cash.getRange("A5:F10").values = [
    ["08/2026", 185000000, 28500000, 55000000, null, 0],
    ["09/2026", 165000000, 28500000, 28000000, null, 216000000],
    ["10/2026", 145000000, 19000000, 18000000, null, 270000000],
    ["11/2026", 132000000, 19000000, 12000000, null, 270000000],
    ["12/2026", 132000000, 19000000, 12000000, null, 270000000],
    ["01/2027", 132000000, 19000000, 12000000, null, 270000000],
  ];
  cash.getRange("E5").formulas = [["=SUM(B5:D5)"]];
  cash.getRange("E5:E10").fillDown();
  cash.getRange("A11:D11").merge();
  cash.getRange("A11").values = [["TỔNG 6 THÁNG ĐẦU"]];
  cash.getRange("E11").formulas = [["=SUM(E5:E10)"]];
  cash.getRange("F11").formulas = [["=SUM(F5:F10)"]];
  styleHeader(cash.getRange("A4:F4"));
  styleBody(cash.getRange("A5:F10"));
  styleTotal(cash.getRange("A11:F11"));
  cash.getRange("B5:F11").format.numberFormat = "#,##0 [$₫-vi-VN]";
  setWidths(cash, { A: 13, B: 18, C: 15, D: 15, E: 18, F: 18 });

  await saveWorkbook(
    workbook,
    "03_expected_approval_pending/01_an_phu_mo_rong_kenh_ban/documents/04_du_toan_chi_phi.xlsx",
    ["Du toan", "Nhu cau dong tien"],
  );
}

async function buildMinhTamPayment() {
  const workbook = Workbook.create();
  const sheet = workbook.worksheets.add("Ke hoach thanh toan");
  titleBlock(sheet, "KẾ HOẠCH CHI PHÍ VÀ THANH TOÁN", "Bản làm việc của Phòng Kế hoạch - cập nhật 11/07/2026", "G");
  sheet.getRange("A4:G4").values = [["Mốc", "Ngày dự kiến", "Tỷ lệ", "Giá trị", "Điều kiện", "Chủ trì", "Trạng thái"]];
  sheet.getRange("A5:G8").values = [
    ["Tạm ứng", new Date("2026-09-10"), 0.2, null, "Ký hợp đồng", "Tài chính", "Chưa duyệt"],
    ["Hoàn tất thiết kế", new Date("2026-10-15"), 0.2, null, "Chốt quy trình", "Dự án", "Dự kiến"],
    ["UAT", new Date("2027-01-20"), 0.5, null, "Biên bản UAT", "Hai nhà máy", "Dự kiến"],
    ["Nghiệm thu", new Date("2027-06-09"), 0.1, null, "Bàn giao", "Ban điều hành", "Dự kiến"],
  ];
  sheet.getRange("D5").formulas = [["=C5*$D$11"]];
  sheet.getRange("D5:D8").fillDown();
  sheet.getRange("A10:C10").merge();
  sheet.getRange("A10").values = [["Tổng tỷ lệ"]];
  sheet.getRange("D10").formulas = [["=SUM(C5:C8)"]];
  sheet.getRange("A11:C11").merge();
  sheet.getRange("A11").values = [["Ngân sách đang lập"]];
  sheet.getRange("D11").values = [[810000000]];
  sheet.getRange("E11:G11").merge();
  sheet.getRange("E11").values = [["Cao hơn con số 780 triệu trong email RFQ"]];
  styleHeader(sheet.getRange("A4:G4"));
  styleBody(sheet.getRange("A5:G8"));
  styleTotal(sheet.getRange("A10:G11"));
  sheet.getRange("B5:B8").format.numberFormat = "dd/mm/yyyy";
  sheet.getRange("C5:C8").format.numberFormat = "0%";
  sheet.getRange("D5:D8").format.numberFormat = "#,##0 [$₫-vi-VN]";
  sheet.getRange("D10").format.numberFormat = "0%";
  sheet.getRange("D11").format.numberFormat = "#,##0 [$₫-vi-VN]";
  setWidths(sheet, { A: 18, B: 15, C: 10, D: 18, E: 27, F: 18, G: 15 });

  const assumptions = workbook.worksheets.add("Gia dinh");
  titleBlock(assumptions, "GIẢ ĐỊNH LẬP NGÂN SÁCH", "Một số mục chưa có xác nhận từ nhà cung cấp", "D");
  assumptions.getRange("A4:D4").values = [["Hạng mục", "Giá trị", "Nguồn", "Ghi chú"]];
  assumptions.getRange("A5:D10").values = [
    ["Số người dùng", 51, "RFP", "45 nghiệp vụ + 6 quản trị"],
    ["Số nhà máy", 2, "RFP", "Dĩ An và Bàu Bàng"],
    ["Thời gian", 9, "Email", "tháng"],
    ["Ngân sách email", 780000000, "Email 10/07", "Khoảng"],
    ["Ngân sách RFP", 800000000, "RFP", "Không vượt quá"],
    ["Ngân sách bảng này", 810000000, "Kế hoạch", "Chưa phê duyệt"],
  ];
  styleHeader(assumptions.getRange("A4:D4"));
  styleBody(assumptions.getRange("A5:D10"));
  assumptions.getRange("B8:B10").format.numberFormat = "#,##0 [$₫-vi-VN]";
  setWidths(assumptions, { A: 25, B: 18, C: 18, D: 30 });

  await saveWorkbook(
    workbook,
    "02_expected_need_more_data/02_co_khi_minh_tam_so_hoa_don_hang/documents/04_ke_hoach_thanh_toan.xlsx",
    ["Ke hoach thanh toan", "Gia dinh"],
  );
}

async function buildHuongTraSheet() {
  const workbook = Workbook.create();
  const sheet = workbook.worksheets.add("Bang gia ghi nhanh");
  titleBlock(sheet, "BẢNG GIÁ VÀ NHU CẦU GHI NHANH", "File do chủ hộ tự tổng hợp - chưa phải yêu cầu chính thức", "F");
  sheet.getRange("A4:F4").values = [["Hạng mục", "Số lượng", "Đơn giá dự kiến", "Thành tiền", "Có cần ngay?", "Ghi chú"]];
  sheet.getRange("A5:F10").values = [
    ["Thiết lập nhận đơn", 1, 85000000, null, "Có", "Chưa rõ tích hợp app giao đồ ăn"],
    ["Báo cáo doanh thu", 12, 3500000, null, "Có", "Theo điểm/tháng"],
    ["Quản lý tồn kho", 12, 6500000, null, "Có thể", "Quản lý nói cần, chủ hộ chưa chốt"],
    ["Đào tạo", 4, 6000000, null, "Có", "Chưa rõ số người"],
    ["Thiết bị tại quầy", 9, 8000000, null, "Chưa rõ", "Có thể tận dụng máy cũ"],
    ["Dự phòng", 1, 30000000, null, "", "Ghi tạm"],
  ];
  sheet.getRange("D5").formulas = [["=B5*C5"]];
  sheet.getRange("D5:D10").fillDown();
  sheet.getRange("A11:C11").merge();
  sheet.getRange("A11").values = [["TỔNG GHI NHANH"]];
  sheet.getRange("D11").formulas = [["=SUM(D5:D10)"]];
  sheet.getRange("E11:F11").merge();
  sheet.getRange("E11").values = [["Chưa gồm VAT; chưa xác định bên ký"]];
  styleHeader(sheet.getRange("A4:F4"));
  styleBody(sheet.getRange("A5:F10"));
  styleTotal(sheet.getRange("A11:F11"));
  sheet.getRange("C5:D11").format.numberFormat = "#,##0 [$₫-vi-VN]";
  setWidths(sheet, { A: 24, B: 10, C: 18, D: 18, E: 15, F: 34 });

  const stores = workbook.worksheets.add("Diem ban");
  titleBlock(stores, "DANH SÁCH ĐIỂM BÁN TẠM THỜI", "Tên điểm và tình trạng được nhập từ tin nhắn, chưa đối chiếu pháp lý", "E");
  stores.getRange("A4:E4").values = [["STT", "Tên điểm", "Địa chỉ ghi nhận", "Tình trạng", "Ghi chú"]];
  stores.getRange("A5:E16").values = [
    [1, "Hương Trà Lê Lợi", "112 Lê Lợi", "Đang bán", "Quán chính"],
    [2, "Hương Trà Nguyễn Huệ", "28 Nguyễn Huệ", "Đang bán", "Địa chỉ trên giấy cũ"],
    [3, "Hương Trà An Cựu", "Khu An Cựu", "Đang bán", "Chưa có số nhà"],
    [4, "Hương Trà Tây Lộc", "Tây Lộc", "Đang bán", ""],
    [5, "Hương Trà Vỹ Dạ", "Vỹ Dạ", "Đang bán", ""],
    [6, "Hương Trà Thuận An", "Thuận An", "Đang bán", "Theo mùa"],
    [7, "Quầy Bệnh viện", "Chưa ghi", "Đang bán", "Hợp tác quầy"],
    [8, "Quầy Đại học", "Chưa ghi", "Đang bán", "Hợp tác quầy"],
    [9, "Điểm online", "Không có", "Đang bán", "Gộp đơn app"],
    [10, "Điểm Phú Bài", "Chưa ký thuê", "Dự kiến", "Có thể lùi"],
    [11, "Điểm Hương Thủy", "Chưa ký thuê", "Dự kiến", ""],
    [12, "Điểm Quảng Điền", "Đang tìm mặt bằng", "Dự kiến", ""],
  ];
  styleHeader(stores.getRange("A4:E4"));
  styleBody(stores.getRange("A5:E16"));
  stores.getRange("D5:D16").conditionalFormats.add("containsText", {
    text: "Dự kiến",
    format: { fill: palette.amberLight, font: { color: palette.amber } },
  });
  setWidths(stores, { A: 7, B: 24, C: 28, D: 14, E: 28 });

  await saveWorkbook(
    workbook,
    "02_expected_need_more_data/03_ho_kinh_doanh_huong_tra/documents/03_bang_gia_va_danh_sach_diem.xlsx",
    ["Bang gia ghi nhanh", "Diem ban"],
  );
}

async function buildSachVietStores() {
  const workbook = Workbook.create();
  const sheet = workbook.worksheets.add("Danh sach diem ban");
  titleBlock(sheet, "DANH SÁCH ĐIỂM BÁN DỰ KIẾN TRIỂN KHAI", "Bản ngày 13/07/2026 - danh sách có thể thay đổi sau khảo sát", "G");
  sheet.getRange("A4:G4").values = [["Mã ngoài", "Tên điểm", "Tỉnh/TP", "Ngày mở", "Đơn/ngày", "Nhóm rollout", "Ghi chú"]];
  const rows = [];
  const provinces = ["TP. Hồ Chí Minh", "Đồng Nai", "Bình Dương"];
  for (let i = 1; i <= 46; i += 1) {
    const province = provinces[i % 3];
    const group = i <= 12 ? "Pilot" : i <= 28 ? "Wave 2" : "Wave 3";
    rows.push([
      `SV-${String(i).padStart(3, "0")}`,
      `Sạch Việt ${i < 10 ? `0${i}` : i}`,
      province,
      i % 11 === 0 ? null : new Date(2024 + (i % 3), i % 12, 1 + (i % 24)),
      55 + ((i * 17) % 140),
      group,
      i === 17 ? "Quản lý vùng chưa xác nhận" : i === 32 ? "Đang sửa cửa hàng" : "",
    ]);
  }
  sheet.getRange(`A5:G${4 + rows.length}`).values = rows;
  styleHeader(sheet.getRange("A4:G4"));
  styleBody(sheet.getRange(`A5:G${4 + rows.length}`));
  sheet.getRange(`D5:D${4 + rows.length}`).format.numberFormat = "dd/mm/yyyy";
  sheet.getRange(`E5:E${4 + rows.length}`).format.numberFormat = "#,##0";
  sheet.getRange(`F5:F${4 + rows.length}`).conditionalFormats.add("containsText", {
    text: "Pilot",
    format: { fill: palette.tealLight, font: { bold: true, color: palette.teal } },
  });
  setWidths(sheet, { A: 12, B: 24, C: 20, D: 14, E: 12, F: 13, G: 30 });
  sheet.freezePanes.freezeRows(4);

  const contacts = workbook.worksheets.add("Dau moi khu vuc");
  titleBlock(contacts, "ĐẦU MỐI KHU VỰC", "Thông tin do Ban Dự án cung cấp", "E");
  contacts.getRange("A4:E4").values = [["Khu vực", "Họ tên", "Vai trò", "Điện thoại", "Email"]];
  contacts.getRange("A5:E8").values = [
    ["Toàn dự án", "Phạm Ngọc Lan", "Điều phối", "0900 000 404", "lan.pham@sachviet.example.com"],
    ["TP. Hồ Chí Minh", "Võ Minh Quân", "Quản lý vùng", "0900 000 414", "quan.vo@sachviet.example.com"],
    ["Đồng Nai", "Nguyễn Hải Hà", "Quản lý vùng", "0900 000 424", "ha.nguyen@sachviet.example.com"],
    ["Bình Dương", "Lê Thùy Anh", "Quản lý vùng", "0900 000 434", "anh.le@sachviet.example.com"],
  ];
  styleHeader(contacts.getRange("A4:E4"));
  styleBody(contacts.getRange("A5:E8"));
  setWidths(contacts, { A: 22, B: 22, C: 20, D: 18, E: 34 });

  await saveWorkbook(
    workbook,
    "03_expected_approval_pending/04_thuc_pham_sach_viet_rollout/documents/03_danh_sach_diem_ban.xlsx",
    ["Danh sach diem ban", "Dau moi khu vuc"],
  );
}

async function buildMekongSchedule() {
  const workbook = Workbook.create();
  const sheet = workbook.worksheets.add("Lich booking");
  titleBlock(sheet, "LỊCH BOOKING VÀ GIAO HÀNG DỰ KIẾN", "Lô hàng MX-SG-2026-09 - cập nhật 14/07/2026", "H");
  sheet.getRange("A4:H4").values = [["Booking", "Container", "Sản phẩm", "Số kiện", "ETD dự kiến", "Cảng đi", "Trạng thái", "Ghi chú"]];
  sheet.getRange("A5:H9").values = [
    ["BK-260901", "CONT-01", "Dried mango", 520, new Date("2026-09-04"), "Cát Lái", "Giữ chỗ", ""],
    ["BK-260902", "CONT-02", "Dried mango", 520, new Date("2026-09-04"), "Cát Lái", "Giữ chỗ", ""],
    ["BK-260903", "CONT-03", "Mixed dried fruit", 460, new Date("2026-09-05"), "Cát Lái", "Giữ chỗ", ""],
    ["BK-260904", "CONT-04", "Mixed dried fruit", 460, new Date("2026-09-05"), "Cát Lái", "Chờ xác nhận", "Packing list đã có"],
    ["BK-260905", "CONT-05", "Chưa phân bổ", 180, new Date("2026-09-08"), "Cát Lái", "Chờ xác nhận", "Không xuất hiện trong packing list draft"],
  ];
  styleHeader(sheet.getRange("A4:H4"));
  styleBody(sheet.getRange("A5:H9"));
  sheet.getRange("D5:D9").format.numberFormat = "#,##0";
  sheet.getRange("E5:E9").format.numberFormat = "dd/mm/yyyy";
  sheet.getRange("G5:G9").conditionalFormats.add("containsText", {
    text: "Chờ",
    format: { fill: palette.amberLight, font: { color: palette.amber } },
  });
  setWidths(sheet, { A: 14, B: 14, C: 24, D: 11, E: 15, F: 13, G: 17, H: 34 });

  const values = workbook.worksheets.add("Doi chieu gia tri");
  titleBlock(values, "ĐỐI CHIẾU GIÁ TRỊ HỒ SƠ", "Bảng do Phòng Logistics ghi nhận, chưa được Phòng Kinh doanh xác nhận", "D");
  values.getRange("A4:D4").values = [["Nguồn", "Giá trị USD", "Điều kiện", "Ghi chú"]];
  values.getRange("A5:D8").values = [
    ["Sales Contract", 86400, "FOB, LC at sight", "Ngày giao 05/09"],
    ["Proforma Invoice", 82800, "CIF, 20% T/T + 80% LC 30 days", "Ngày giao 10/09"],
    ["Lịch booking", null, "5 booking slots", "Không có giá trị"],
    ["Packing List Draft", null, "4 containers", "Chưa phải bản cuối"],
  ];
  styleHeader(values.getRange("A4:D4"));
  styleBody(values.getRange("A5:D8"));
  values.getRange("B5:B8").format.numberFormat = "$#,##0";
  setWidths(values, { A: 25, B: 18, C: 34, D: 30 });

  await saveWorkbook(
    workbook,
    "02_expected_need_more_data/05_xuat_khau_mekong_trade_finance/documents/04_lich_giao_hang.xlsx",
    ["Lich booking", "Doi chieu gia tri"],
  );
}

async function buildBacSonBidBudget() {
  const workbook = Workbook.create();
  const budget = workbook.worksheets.add("Du toan de xuat");
  titleBlock(budget, "DỰ TOÁN NGUỒN LỰC GÓI BẮC SƠN", "Bản làm việc ngày 19/07/2026 - chưa được phê duyệt", "G");
  budget.getRange("A4:G4").values = [["Hạng mục", "Số lượng", "Đơn vị", "Đơn giá", "Thành tiền", "Thời điểm chi", "Ghi chú"]];
  budget.getRange("A5:G11").values = [
    ["Nhân sự thường trực", 18, "người x 10 tháng", 10500000, null, "Hàng tháng", "Hồ sơ yêu cầu nêu tối thiểu 24 người"],
    ["Điều phối vùng", 3, "người x 10 tháng", 18000000, null, "Hàng tháng", ""],
    ["Đào tạo tại 12 đơn vị", 12, "lớp", 12000000, null, "Tháng 1-2", "Chưa có lịch khảo sát"],
    ["Thiết lập báo cáo", 1, "gói", 240000000, null, "Tháng 1-3", "Chưa có tài liệu tích hợp"],
    ["Chi phí đi địa bàn", 60, "chuyến", 3800000, null, "Theo tiến độ", "Ước tính"],
    ["Bảo đảm dự thầu", 1, "khoản", 60000000, null, "Trước nộp hồ sơ", "Hoàn lại nếu không trúng"],
    ["Dự phòng", 0.08, "%", null, null, "Khi phát sinh", "Trên chi phí trước dự phòng"],
  ];
  budget.getRange("E5").formulas = [["=B5*10*D5"]];
  budget.getRange("E6").formulas = [["=B6*10*D6"]];
  budget.getRange("E7").formulas = [["=B7*D7"]];
  budget.getRange("E7:E10").fillDown();
  budget.getRange("E11").formulas = [["=SUM(E5:E10)*B11"]];
  budget.getRange("A12:D12").merge();
  budget.getRange("A12").values = [["TỔNG DỰ TOÁN NỘI BỘ"]];
  budget.getRange("E12").formulas = [["=SUM(E5:E11)"]];
  budget.getRange("F12:G12").merge();
  budget.getRange("F12").values = [["Chưa gồm VAT và bảo lãnh thực hiện"]];
  styleHeader(budget.getRange("A4:G4"));
  styleBody(budget.getRange("A5:G11"));
  styleTotal(budget.getRange("A12:G12"));
  budget.getRange("B11").format.numberFormat = "0%";
  budget.getRange("D5:E12").format.numberFormat = "#,##0 [$₫-vi-VN]";
  setWidths(budget, { A: 27, B: 11, C: 18, D: 17, E: 18, F: 18, G: 34 });

  const schedule = workbook.worksheets.add("Tien do");
  titleBlock(schedule, "TIẾN ĐỘ HUY ĐỘNG DỰ KIẾN", "Giả định nhận thông báo kết quả ngày 10/08/2026", "F");
  schedule.getRange("A4:F4").values = [["Mốc", "Bắt đầu", "Kết thúc", "Phụ thuộc", "Chủ trì", "Tình trạng"]];
  schedule.getRange("A5:F10").values = [
    ["Phát hành bảo đảm dự thầu", new Date("2026-07-25"), new Date("2026-07-28"), "Ngân hàng phê duyệt", "Tài chính", "Chưa gửi"],
    ["Khảo sát địa điểm", new Date("2026-08-01"), new Date("2026-08-12"), "Lịch từ Trung tâm", "Vận hành", "Chưa có lịch"],
    ["Tuyển bổ sung", new Date("2026-08-05"), new Date("2026-08-28"), "Phê duyệt 24 vị trí", "Nhân sự", "Mới duyệt 18"],
    ["Đào tạo", new Date("2026-08-20"), new Date("2026-09-10"), "Khảo sát hoàn tất", "Dự án", "Dự kiến"],
    ["Chạy thử", new Date("2026-09-05"), new Date("2026-09-14"), "Hạ tầng và phân quyền", "Dự án", "Dự kiến"],
    ["Vận hành", new Date("2026-09-15"), new Date("2027-06-30"), "Nghiệm thu chạy thử", "Vận hành", "Dự kiến"],
  ];
  styleHeader(schedule.getRange("A4:F4"));
  styleBody(schedule.getRange("A5:F10"));
  schedule.getRange("B5:C10").format.numberFormat = "dd/mm/yyyy";
  setWidths(schedule, { A: 25, B: 14, C: 14, D: 30, E: 17, F: 17 });

  await saveWorkbook(workbook, "03_expected_approval_pending/06_bac_son_goi_van_hanh_cong/documents/04_du_toan_va_tien_do.xlsx", ["Du toan de xuat", "Tien do"]);
}

async function buildDaiHaCapacity() {
  const workbook = Workbook.create();
  const routes = workbook.worksheets.add("San luong tuyen");
  titleBlock(routes, "SẢN LƯỢNG TUYẾN VÀ DỰ BÁO CAO ĐIỂM", "Nguồn tổng hợp điều phối - chưa đối chiếu hóa đơn vận chuyển", "G");
  routes.getRange("A4:G4").values = [["Cụm tuyến", "Tỉnh", "Chuyến T6", "Dự báo T10", "Tăng trưởng", "Thiết bị theo dõi", "Ghi chú"]];
  routes.getRange("A5:G12").values = [
    ["Miền Bắc", "Hà Nội/Hải Phòng", 310, 420, null, 285, "Thiếu thiết bị so với chuyến"],
    ["Bắc Trung Bộ", "Thanh Hóa/Nghệ An", 145, 220, null, 132, ""],
    ["Miền Trung", "Đà Nẵng/Quảng Nam", 188, 295, null, 171, "Tỷ lệ mất tín hiệu cao"],
    ["Nam Trung Bộ", "Khánh Hòa/Bình Định", 116, 175, null, 105, ""],
    ["Đông Nam Bộ", "TP.HCM/Bình Dương/Đồng Nai", 392, 540, null, 348, "Cao điểm cuối tuần"],
    ["Tây Nam Bộ", "Cần Thơ/An Giang/Đồng Tháp", 214, 310, null, 187, "Chưa có tuyến dự phòng"],
    ["Tuyến khác", "6-10 tỉnh chưa chốt", 73, 140, null, 40, "Danh sách tỉnh thay đổi"],
    ["TỔNG", "", null, null, null, null, ""],
  ];
  routes.getRange("E5").formulas = [["=(D5-C5)/C5"]];
  routes.getRange("E5:E11").fillDown();
  routes.getRange("C12").formulas = [["=SUM(C5:C11)"]];
  routes.getRange("D12").formulas = [["=SUM(D5:D11)"]];
  routes.getRange("F12").formulas = [["=SUM(F5:F11)"]];
  styleHeader(routes.getRange("A4:G4"));
  styleBody(routes.getRange("A5:G11"));
  styleTotal(routes.getRange("A12:G12"));
  routes.getRange("C5:D12").format.numberFormat = "#,##0";
  routes.getRange("E5:E11").format.numberFormat = "0.0%";
  routes.getRange("F5:F12").format.numberFormat = "#,##0";
  setWidths(routes, { A: 20, B: 30, C: 12, D: 13, E: 13, F: 18, G: 30 });

  const cost = workbook.worksheets.add("Gia thanh so bo");
  titleBlock(cost, "GIÁ THÀNH VẬN HÀNH SƠ BỘ", "Giả định do Đại Hà cung cấp, chưa phải đề xuất của OPC", "E");
  cost.getRange("A4:E4").values = [["Hạng mục", "Chi phí tháng", "Cơ sở", "Độ chắc chắn", "Ghi chú"]];
  cost.getRange("A5:E10").values = [
    ["Nhân sự 24/7", 118000000, "12 người x ca", "Thấp", "Chưa tính ngày lễ"],
    ["Hạ tầng cảnh báo", 32000000, "2.100 chuyến", "Trung bình", "Chưa có API sandbox"],
    ["Đường truyền và SMS", 14000000, "Ước tính", "Thấp", ""],
    ["Điều phối sự cố", 21000000, "2 đầu mối", "Trung bình", ""],
    ["Dự phòng bồi thường", 18000000, "Lịch sử tháng 6", "Thấp", "Không có tổng mẫu"],
    ["TỔNG", null, "", "", ""],
  ];
  cost.getRange("B10").formulas = [["=SUM(B5:B9)"]];
  styleHeader(cost.getRange("A4:E4"));
  styleBody(cost.getRange("A5:E9"));
  styleTotal(cost.getRange("A10:E10"));
  cost.getRange("B5:B10").format.numberFormat = "#,##0 [$₫-vi-VN]";
  setWidths(cost, { A: 26, B: 20, C: 24, D: 16, E: 30 });

  await saveWorkbook(workbook, "02_expected_need_more_data/07_dai_ha_chuoi_lanh_bac_nam/documents/03_san_luong_tuyen_va_nang_luc.xlsx", ["San luong tuyen", "Gia thanh so bo"]);
}

async function buildHocSaoPlan() {
  const workbook = Workbook.create();
  const pricing = workbook.worksheets.add("Bao gia du kien");
  titleBlock(pricing, "BẢNG GIÁ VÀ KẾ HOẠCH THANH TOÁN", "Học Sao - bản phê duyệt ngân sách ngày 10/07/2026", "G");
  pricing.getRange("A4:G4").values = [["Hạng mục", "Số lượng", "Đơn giá", "Thành tiền", "Mốc thanh toán", "Tỷ lệ", "Ghi chú"]];
  pricing.getRange("A5:G10").values = [
    ["Khảo sát và thiết kế", 1, 85000000, null, "Ký hợp đồng", 0.3, ""],
    ["Cấu hình luồng đăng ký", 1, 145000000, null, "Sau thiết kế", 0, ""],
    ["Đối soát học phí", 1, 120000000, null, "UAT", 0.4, ""],
    ["Báo cáo vận hành", 1, 78000000, null, "UAT", 0, ""],
    ["Đào tạo và hỗ trợ", 4, 22000000, null, "Nghiệm thu", 0.3, "Một lớp/trung tâm cụm"],
    ["Dự phòng", 1, 45000000, null, "Khi phát sinh", 0, "Phải có phê duyệt"],
  ];
  pricing.getRange("D5").formulas = [["=B5*C5"]];
  pricing.getRange("D5:D10").fillDown();
  pricing.getRange("A11:C11").merge();
  pricing.getRange("A11").values = [["TỔNG TRƯỚC VAT"]];
  pricing.getRange("D11").formulas = [["=SUM(D5:D10)"]];
  pricing.getRange("E11:G11").merge();
  pricing.getRange("E11").values = [["Ngân sách tối đa đã gồm VAT: 620.000.000"]];
  styleHeader(pricing.getRange("A4:G4"));
  styleBody(pricing.getRange("A5:G10"));
  styleTotal(pricing.getRange("A11:G11"));
  pricing.getRange("C5:D11").format.numberFormat = "#,##0 [$₫-vi-VN]";
  pricing.getRange("F5:F10").format.numberFormat = "0%";
  setWidths(pricing, { A: 27, B: 10, C: 17, D: 18, E: 18, F: 10, G: 28 });

  const centers = workbook.worksheets.add("Trung tam");
  titleBlock(centers, "PHẠM VI 6 TRUNG TÂM THỬ NGHIỆM", "Số lượng học viên hoạt động tháng 06/2026", "F");
  centers.getRange("A4:F4").values = [["Trung tâm", "Thành phố", "Học viên", "Nhân sự", "Ngày sẵn sàng UAT", "Đầu mối"]];
  centers.getRange("A5:F10").values = [
    ["Phố Huế", "Hà Nội", 1950, 38, new Date("2026-09-15"), "Hoàng Minh Anh"],
    ["Cầu Giấy", "Hà Nội", 1720, 33, new Date("2026-09-15"), "Đào Thu Mai"],
    ["Hà Đông", "Hà Nội", 1380, 28, new Date("2026-09-17"), "Nguyễn Trọng Hải"],
    ["Long Biên", "Hà Nội", 1240, 25, new Date("2026-09-17"), "Lê Minh Hương"],
    ["Lạch Tray", "Hải Phòng", 1510, 31, new Date("2026-09-20"), "Phạm Anh Tú"],
    ["Lê Hồng Phong", "Hải Phòng", 1200, 25, new Date("2026-09-20"), "Vũ Ngọc Lan"],
  ];
  styleHeader(centers.getRange("A4:F4"));
  styleBody(centers.getRange("A5:F10"));
  centers.getRange("C5:D10").format.numberFormat = "#,##0";
  centers.getRange("E5:E10").format.numberFormat = "dd/mm/yyyy";
  setWidths(centers, { A: 22, B: 16, C: 12, D: 11, E: 20, F: 24 });

  await saveWorkbook(workbook, "02_expected_need_more_data/08_hoc_sao_thu_nghiem_dang_ky/documents/04_bang_gia_va_ke_hoach.xlsx", ["Bao gia du kien", "Trung tam"]);
}

async function buildNamVietSla() {
  const workbook = Workbook.create();
  const sla = workbook.worksheets.add("SLA 12 thang");
  titleBlock(sla, "BÁO CÁO SLA DỊCH VỤ 12 THÁNG", "Kỳ 07/2025-06/2026 - dữ liệu do Phòng Vận hành xuất", "G");
  sla.getRange("A4:G4").values = [["Tháng", "Yêu cầu", "Đúng hạn", "Tỷ lệ", "Sự cố", "Service credit", "Ghi chú"]];
  const months = ["07/2025", "08/2025", "09/2025", "10/2025", "11/2025", "12/2025", "01/2026", "02/2026", "03/2026", "04/2026", "05/2026", "06/2026"];
  const requests = [3810, 3940, 4055, 4220, 4480, 4710, 3985, 4100, 4370, 4520, 4690, 4880];
  const rates = [0.986, 0.982, 0.981, 0.979, 0.976, 0.974, 0.983, 0.980, 0.971, 0.978, 0.969, 0.965];
  const rows = months.map((month, index) => [month, requests[index], Math.round(requests[index] * rates[index]), null, index % 4, index >= 8 ? "Chưa tính" : "Không", index === 10 ? "Có khiếu nại miền Trung" : ""]);
  sla.getRange("A5:G16").values = rows;
  sla.getRange("D5").formulas = [["=C5/B5"]];
  sla.getRange("D5:D16").fillDown();
  sla.getRange("A17:C17").merge();
  sla.getRange("A17").values = [["TỶ LỆ BÌNH QUÂN GIA QUYỀN"]];
  sla.getRange("D17").formulas = [["=SUM(C5:C16)/SUM(B5:B16)"]];
  sla.getRange("E17").formulas = [["=SUM(E5:E16)"]];
  sla.getRange("F17:G17").merge();
  sla.getRange("F17").values = [["Email đề nghị gia hạn nêu 97,8%"]];
  styleHeader(sla.getRange("A4:G4"));
  styleBody(sla.getRange("A5:G16"));
  styleTotal(sla.getRange("A17:G17"));
  sla.getRange("B5:C16").format.numberFormat = "#,##0";
  sla.getRange("D5:D17").format.numberFormat = "0.0%";
  setWidths(sla, { A: 12, B: 12, C: 12, D: 11, E: 10, F: 18, G: 32 });

  const debt = workbook.worksheets.add("Cong no");
  titleBlock(debt, "CÔNG NỢ LIÊN QUAN KỲ GIA HẠN", "Bảng tạm của Phòng Tài chính ngày 18/07/2026", "E");
  debt.getRange("A4:E4").values = [["Hóa đơn", "Tháng", "Giá trị", "Hạn thanh toán", "Tình trạng"]];
  debt.getRange("A5:E8").values = [
    ["NV-0526", "05/2026", 116000000, new Date("2026-07-05"), "Chờ biên bản đối soát"],
    ["NV-0626", "06/2026", 116000000, new Date("2026-08-05"), "Chưa đến hạn"],
    ["NV-SC03", "Điều chỉnh", -18000000, null, "Chưa thống nhất service credit"],
    ["TỔNG", "", null, null, ""],
  ];
  debt.getRange("C8").formulas = [["=SUM(C5:C7)"]];
  styleHeader(debt.getRange("A4:E4"));
  styleBody(debt.getRange("A5:E7"));
  styleTotal(debt.getRange("A8:E8"));
  debt.getRange("C5:C8").format.numberFormat = "#,##0 [$₫-vi-VN]";
  debt.getRange("D5:D7").format.numberFormat = "dd/mm/yyyy";
  setWidths(debt, { A: 18, B: 15, C: 20, D: 18, E: 32 });

  await saveWorkbook(workbook, "02_expected_need_more_data/09_nam_viet_gia_han_dich_vu/documents/02_bao_cao_sla_12_thang.xlsx", ["SLA 12 thang", "Cong no"]);
}

async function buildAnLacPatientSample() {
  const workbook = Workbook.create();
  const sample = workbook.worksheets.add("Lich hen mau");
  titleBlock(sample, "DỮ LIỆU LỊCH HẸN MẪU", "Trích xuất từ môi trường vận hành - CHƯA ẨN DANH", "H");
  sample.getRange("A4:H4").values = [["Mã BN", "Họ tên", "Năm sinh", "Điện thoại", "CCCD", "Chuyên khoa", "Ngày hẹn", "Ghi chú"]];
  sample.getRange("A5:H12").values = [
    ["BN-24018", "Nguyễn Minh Khôi", 1987, "0900000911", "079087000911", "Tim mạch", new Date("2026-08-16"), "Tái khám sau điều trị tăng huyết áp"],
    ["BN-24019", "Trần Thu Ngọc", 1994, "0900000912", "079194000912", "Sản", new Date("2026-08-16"), "Nhắc mang kết quả xét nghiệm"],
    ["BN-24020", "Lê Hoàng Nam", 1978, "0900000913", "079078000913", "Nội tiết", new Date("2026-08-17"), "Theo dõi đường huyết"],
    ["BN-24021", "Phạm Gia Hân", 2001, "0900000914", "079201000914", "Da liễu", new Date("2026-08-17"), "Không gọi trong giờ hành chính"],
    ["BN-24022", "Võ Thanh Tùng", 1969, "0900000915", "079069000915", "Tim mạch", new Date("2026-08-18"), "Người nhà nhận tin nhắn"],
    ["BN-24023", "Đặng Mỹ Linh", 1982, "0900000916", "079182000916", "Nội tổng quát", new Date("2026-08-18"), "Cần xác nhận lại số điện thoại"],
    ["BN-24024", "Bùi Anh Quân", 1990, "0900000917", "079090000917", "Tai mũi họng", new Date("2026-08-19"), ""],
    ["BN-24025", "Hồ Ngọc Mai", 1985, "0900000918", "079185000918", "Sản", new Date("2026-08-19"), "Có yêu cầu giữ kín nội dung lịch hẹn"],
  ];
  styleHeader(sample.getRange("A4:H4"));
  styleBody(sample.getRange("A5:H12"));
  sample.getRange("C5:C12").format.numberFormat = "0";
  sample.getRange("D5:E12").format.numberFormat = "@";
  sample.getRange("G5:G12").format.numberFormat = "dd/mm/yyyy";
  sample.getRange("A1:H2").format.fill = palette.redLight;
  sample.getRange("A1").format.font = { bold: true, color: palette.red, size: 16 };
  setWidths(sample, { A: 13, B: 23, C: 11, D: 17, E: 19, F: 20, G: 15, H: 38 });

  const payments = workbook.worksheets.add("Thanh toan mau");
  titleBlock(payments, "GIAO DỊCH THU PHÍ MẪU", "Dữ liệu hư cấu nhưng có cấu trúc tương tự dữ liệu thật", "F");
  payments.getRange("A4:F4").values = [["Mã BN", "Ngày", "Dịch vụ", "Số tiền", "Tình trạng", "Mã giao dịch"]];
  payments.getRange("A5:F10").values = [
    ["BN-24018", new Date("2026-07-18"), "Khám tim mạch", 650000, "Đã thu", "GD-AL-88101"],
    ["BN-24019", new Date("2026-07-20"), "Khám sản", 500000, "Đã thu", "GD-AL-88102"],
    ["BN-24020", new Date("2026-07-21"), "Khám nội tiết", 550000, "Còn thiếu", "GD-AL-88103"],
    ["BN-24021", new Date("2026-07-22"), "Khám da liễu", 450000, "Đã thu", "GD-AL-88104"],
    ["BN-24022", new Date("2026-07-23"), "Khám tim mạch", 650000, "Hoàn một phần", "GD-AL-88105"],
    ["BN-24023", new Date("2026-07-24"), "Khám nội", 400000, "Đã thu", "GD-AL-88106"],
  ];
  styleHeader(payments.getRange("A4:F4"));
  styleBody(payments.getRange("A5:F10"));
  payments.getRange("B5:B10").format.numberFormat = "dd/mm/yyyy";
  payments.getRange("D5:D10").format.numberFormat = "#,##0 [$₫-vi-VN]";
  setWidths(payments, { A: 14, B: 14, C: 24, D: 18, E: 18, F: 20 });

  await saveWorkbook(workbook, "02_expected_need_more_data/10_an_lac_nhac_lich_y_te/documents/03_du_lieu_mau_benh_nhan.xlsx", ["Lich hen mau", "Thanh toan mau"]);
}

await fs.mkdir(outputRoot, { recursive: true });
await fs.mkdir(qaRoot, { recursive: true });
await buildAnPhuBudget();
await buildMinhTamPayment();
await buildHuongTraSheet();
await buildSachVietStores();
await buildMekongSchedule();
await buildBacSonBidBudget();
await buildDaiHaCapacity();
await buildHocSaoPlan();
await buildNamVietSla();
await buildAnLacPatientSample();
console.log(`Created ten opportunity workbooks under ${outputRoot}`);
