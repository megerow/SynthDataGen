USE [ExampleDb]
GO
SET ANSI_NULLS ON
GO
SET QUOTED_IDENTIFIER ON
GO
CREATE TABLE [dbo].[Accounts](
	[AccountId] [int] IDENTITY(1,1) NOT NULL,
	[AccountName] [nvarchar](100) NOT NULL,
	[Balance] [decimal](12, 2) NOT NULL,
	[OpenedOn] [datetime2](7) NOT NULL,
	[Notes] [nvarchar](max) NULL,
	[RowVer] [timestamp] NOT NULL,
 CONSTRAINT [PK_Accounts] PRIMARY KEY CLUSTERED 
(
	[AccountId] ASC
)WITH (PAD_INDEX = OFF, STATISTICS_NORECOMPUTE = OFF, IGNORE_DUP_KEY = OFF, ALLOW_ROW_LOCKS = ON, ALLOW_PAGE_LOCKS = ON, OPTIMIZE_FOR_SEQUENTIAL_KEY = OFF) ON [PRIMARY]
) ON [PRIMARY] TEXTIMAGE_ON [PRIMARY]
GO
CREATE TABLE [dbo].[Entries](
	[EntryId] [int] IDENTITY(1,1) NOT NULL,
	[AccountId] [int] NOT NULL,
	[Amount] [money] NOT NULL,
	[PostedOn] [date] NOT NULL,
	[Kind] [varchar](10) NOT NULL,
	[CreatedAt] [datetime] NOT NULL,
 CONSTRAINT [PK_Entries] PRIMARY KEY CLUSTERED ([EntryId] ASC) ON [PRIMARY]
) ON [PRIMARY]
GO
ALTER TABLE [dbo].[Entries] ADD  CONSTRAINT [DF_Entries_CreatedAt]  DEFAULT (getdate()) FOR [CreatedAt]
GO
ALTER TABLE [dbo].[Entries]  WITH CHECK ADD  CONSTRAINT [FK_Entries_Accounts] FOREIGN KEY([AccountId])
REFERENCES [dbo].[Accounts] ([AccountId])
GO
ALTER TABLE [dbo].[Entries] CHECK CONSTRAINT [FK_Entries_Accounts]
GO
ALTER TABLE [dbo].[Entries]  WITH CHECK ADD  CONSTRAINT [CK_Entries_Kind] CHECK  (([Kind]='debit' OR [Kind]='credit'))
GO
ALTER TABLE [dbo].[Entries] CHECK CONSTRAINT [CK_Entries_Kind]
GO
CREATE NONCLUSTERED INDEX [IX_Entries_Account] ON [dbo].[Entries] ([AccountId] ASC) WITH (PAD_INDEX = OFF) ON [PRIMARY]
GO
