import 'package:flutter_test/flutter_test.dart';
import 'package:smart_cart_mobile/models/order_model.dart';
import 'package:smart_cart_mobile/screens/portal_gateway_screen.dart';
import 'package:flutter/material.dart';

void main() {
  test('OrderModel parses itemized order JSON and computes subtotal', () {
    final order = OrderModel.fromJson({
      'id': 12,
      'order_number': 'ORD-12345',
      'status': 'PACKING_CONFIRMED',
      'total_amount': 140.0,
      'delivery_fee': 20.0,
      'payment_mode': 'UPI',
      'payment_status': 'PENDING',
      'delivery_code': '482910',
      'delivery_address': 'Indiranagar, Bengaluru',
      'items': [
        {
          'id': 1,
          'product_name': 'Aashirvaad Atta',
          'brand': 'Aashirvaad',
          'packed_quantity': 2.0,
          'unit': 'kg',
          'unit_price': 60.0,
          'subtotal': 120.0,
          'is_available': true,
        },
      ],
    });

    expect(order.orderNumber, 'ORD-12345');
    expect(order.deliveryFee, 20.0);
    expect(order.itemsSubtotal, 120.0);
    expect(order.items.length, 1);
    expect(order.items.first.productName, 'Aashirvaad Atta');
  });

  testWidgets('PortalGatewayScreen renders all four role portals', (WidgetTester tester) async {
    String? selectedPortal;

    await tester.pumpWidget(
      MaterialApp(
        home: PortalGatewayScreen(
          onSelectPortal: (role) => selectedPortal = role,
        ),
      ),
    );

    expect(find.text('Smart Cart AI'), findsOneWidget);
    expect(find.text('Customer Grocery App'), findsOneWidget);
    expect(find.text('Kirana Merchant Partner'), findsOneWidget);
    expect(find.text('Delivery Rider Portal'), findsOneWidget);
    expect(find.text('Admin Command Center'), findsOneWidget);

    await tester.tap(find.text('Enter Customer Portal'));
    await tester.pump();
    expect(selectedPortal, 'customer');
  });
}
