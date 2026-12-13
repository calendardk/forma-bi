# Từ điển chỉ số chính thức của Olist Studio

Đây là định nghĩa của bản phân tích local. Có thể khác một số chi tiết KPI trong kho MySQL gốc.

## Tổng số đơn (orders)

Đơn vị: đơn. Số order_id duy nhất theo ngày đặt, gồm mọi trạng thái trừ khi lọc.

## Lượng đặt (items)

Đơn vị: món. Mỗi dòng order_items là một món; không cộng số thứ tự order_item_id.

## Giá trị hàng đặt (GMV) (gmv)

Đơn vị: BRL. Tổng price của dòng hàng, không gồm phí vận chuyển; không phải doanh thu thuần hoặc tiền thu thực tế.

## Phí vận chuyển (freight)

Đơn vị: BRL. Tổng freight_value ghi trên dòng hàng.

## Khách mua duy nhất (customers)

Đơn vị: khách. Đếm customer_unique_id duy nhất của đơn phát sinh trong khoảng lọc.

## Sản phẩm được đặt (products)

Đơn vị: SKU. Số mã product_id khác nhau có dòng hàng trong khoảng.

## Giá trị hàng TB/đơn có hàng (avg_order_value)

Đơn vị: BRL/đơn. Tổng giá trị hàng chia số đơn có dòng hàng trong phạm vi. Nếu lọc nhóm chỉ tính phần giá trị thuộc nhóm.

## Tỷ lệ giao trễ (late_rate)

Đơn vị: %. Số đơn đã giao có ngày nhận muộn hơn ngày hẹn, chia số đơn đã giao có đủ ngày nhận và hẹn; so theo ngày lịch.

## Thời gian giao TB (avg_delivery_days)

Đơn vị: ngày. Trung bình số ngày từ đặt đến nhận, chỉ đơn delivered có thời gian hợp lệ.

## Điểm đánh giá TB (avg_review)

Đơn vị: /5. Trung bình điểm đánh giá; lấy bản trả lời mới nhất trên mỗi đơn nếu có nhiều đánh giá.

## Tỷ lệ đánh giá thấp (low_review_rate)

Đơn vị: %. Đơn có điểm 1 hoặc 2 chia số đơn có đánh giá.

## Tỷ lệ hủy đơn (cancel_rate)

Đơn vị: %. Đơn có trạng thái canceled chia tổng đơn; trạng thái ghi trong bản dữ liệu, không phải ảnh chụp tại ngày đặt.

## Đơn đã giao (delivered_orders)

Đơn vị: đơn. Số đơn có trạng thái delivered trong bản dữ liệu, theo ngày đặt.