-- A small web shop. All data is synthetic.
CREATE DATABASE Shop;
GO
ALTER DATABASE Shop SET RECOVERY FULL;          -- log backups, and with them point-in-time restore
ALTER DATABASE Shop SET PAGE_VERIFY CHECKSUM;   -- damaged pages are noticed when they are read
ALTER DATABASE Shop SET READ_COMMITTED_SNAPSHOT ON;
GO
USE Shop;
GO
CREATE TABLE dbo.Products (
    ProductId int           NOT NULL CONSTRAINT PK_Products PRIMARY KEY,
    Name      nvarchar(80)  NOT NULL,
    Price     decimal(9, 2) NOT NULL
);
CREATE TABLE dbo.Orders (
    OrderId   int IDENTITY   NOT NULL CONSTRAINT PK_Orders PRIMARY KEY,
    ClientRef bigint         NULL,   -- the number the client gave the order; NULL for seeded orders
    PlacedAt  datetime2(3)   NOT NULL,
    Total     decimal(11, 2) NOT NULL
);
CREATE UNIQUE INDEX UX_Orders_ClientRef ON dbo.Orders (ClientRef) WHERE ClientRef IS NOT NULL;
CREATE TABLE dbo.OrderLines (
    OrderId   int           NOT NULL CONSTRAINT FK_OrderLines_Orders REFERENCES dbo.Orders,
    LineNumber tinyint      NOT NULL,
    ProductId int           NOT NULL CONSTRAINT FK_OrderLines_Products REFERENCES dbo.Products,
    Quantity  smallint      NOT NULL,
    UnitPrice decimal(9, 2) NOT NULL,
    CONSTRAINT PK_OrderLines PRIMARY KEY (OrderId, LineNumber)
);
GO
-- One order with two lines, all or nothing. Returns the total, which the client writes down.
CREATE PROCEDURE dbo.PlaceOrder @ClientRef bigint
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;
    DECLARE @lines TABLE (LineNumber tinyint, ProductId int, Quantity smallint, UnitPrice decimal(9, 2));

    INSERT @lines
    SELECT n.value, p.ProductId, 1 + (@ClientRef + n.value) % 4, p.Price
    FROM GENERATE_SERIES(1, 2) AS n
    JOIN dbo.Products AS p ON p.ProductId = 1 + (@ClientRef * 7 + n.value) % 500;

    DECLARE @total decimal(11, 2) = (SELECT SUM(Quantity * UnitPrice) FROM @lines);

    BEGIN TRANSACTION;
        INSERT dbo.Orders (ClientRef, PlacedAt, Total) VALUES (@ClientRef, SYSUTCDATETIME(), @total);
        INSERT dbo.OrderLines (OrderId, LineNumber, ProductId, Quantity, UnitPrice)
        SELECT SCOPE_IDENTITY(), LineNumber, ProductId, Quantity, UnitPrice FROM @lines;
    COMMIT;

    SELECT @total AS Total;
END;
GO
-- The client may place orders and nothing else. Its login is created on both servers with the same SID
-- (see lab.create_login), so this user still works after the database is restored on the other server.
CREATE USER shop_app FOR LOGIN shop_app;
GRANT EXECUTE ON dbo.PlaceOrder TO shop_app;
GO
