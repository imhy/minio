use parquet::{arrow::ArrowWriter, basic::Compression, file::properties::WriterProperties};
use std::{env, fs::File, io::BufWriter, path::PathBuf, time::Instant};
use tpchgen::generators::LineItemGenerator;
use tpchgen_arrow::{LineItemArrow, arrow::array::RecordBatchReader};

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let path = PathBuf::from(env::args_os().nth(1).expect("provide an output path"));
    let target: usize = 50_000_000;
    // SF10 supplies more than 50M rows. Keep a deterministic prefix of a single stream.
    let batches = LineItemArrow::new(LineItemGenerator::new(10.0, 1, 1)).with_batch_size(100_000);
    let props = WriterProperties::builder()
        .set_compression(Compression::SNAPPY)
        .set_max_row_group_row_count(Some(500_000))
        .build();
    let mut file = File::create_new(&path)?;
    let start = Instant::now();
    let mut writer =
        ArrowWriter::try_new(BufWriter::new(&mut file), batches.schema(), Some(props))?;
    let mut rows = 0;
    for batch in batches {
        let batch = batch?;
        let n = batch.num_rows().min(target - rows);
        writer.write(&batch.slice(0, n))?;
        rows += n;
        if rows % 5_000_000 == 0 {
            eprintln!("{} rows in {:.2}s", rows, start.elapsed().as_secs_f64());
        }
        if rows == target {
            break;
        }
    }
    let metadata = writer.close()?;
    assert_eq!(rows, target);
    assert_eq!(metadata.file_metadata().num_rows(), target as i64);
    file.sync_all()?;
    println!(
        "{} rows, {} bytes, {:.3}s",
        rows,
        file.metadata()?.len(),
        start.elapsed().as_secs_f64()
    );
    Ok(())
}
