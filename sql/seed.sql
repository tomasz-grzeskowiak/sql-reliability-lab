-- 500 products, 200,000 orders, 500,000 order lines. The same rows every time.
USE Shop;
GO
SET NOCOUNT ON;
INSERT dbo.Products WITH (TABLOCK) (ProductId, Name, Price)
SELECT value, CONCAT(N'Product ', value), 5 + value * 37 % 400 + 0.95
FROM GENERATE_SERIES(1, 500);

SET IDENTITY_INSERT dbo.Orders ON;
INSERT dbo.Orders WITH (TABLOCK) (OrderId, PlacedAt, Total)
SELECT value, DATEADD(MINUTE, value, '2025-01-01'), 0
FROM GENERATE_SERIES(1, 200000);
SET IDENTITY_INSERT dbo.Orders OFF;

INSERT dbo.OrderLines WITH (TABLOCK) (OrderId, LineNumber, ProductId, Quantity, UnitPrice)
SELECT o.value, l.value, p.ProductId, 1 + (o.value + l.value) % 4, p.Price
FROM GENERATE_SERIES(1, 200000) AS o
JOIN GENERATE_SERIES(1, 4) AS l ON l.value <= 1 + o.value % 4
JOIN dbo.Products AS p ON p.ProductId = 1 + (o.value * 13 + l.value * 101) % 500;

UPDATE o SET Total = t.Total
FROM dbo.Orders AS o
JOIN (SELECT OrderId, SUM(Quantity * UnitPrice) AS Total FROM dbo.OrderLines GROUP BY OrderId) AS t
  ON t.OrderId = o.OrderId;
GO
