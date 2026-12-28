#engine v8
#define SETTINGS_MODULE "AstroVault"
#define TITLE "AstroVault"
#include <pjsr/astrometry/ImageSolverEngine.js>

/*
 * AstroVault: finds the sky position of images with PixInsight's image solver and the Gaia files on this computer.
 * astrovault/platesolve.py writes the job. Images are only read; nothing is saved and nothing is downloaded.
 */
var job = JSON.parse( File.readTextFile( jsArguments[0] ) );
var state = { done: 0, finished: false, error: null, results: [] };

function report()
{
   File.writeTextFile( job.status + ".tmp", JSON.stringify( state ) );
   if ( File.exists( job.status ) )
      File.remove( job.status );
   File.move( job.status + ".tmp", job.status );
}

function solve( image )
{
   var windows = ImageWindow.open( image.path, "", "non-interactive" );
   try
   {
      var window = windows[image.index];
      if ( !window )
         throw new Error( "The image could not be opened" );
      var solver = new ImageSolver;
      solver.useDefaultSettings = true;
      solver.interactive = false;
      solver.initialize( window, false );
      solver.solverCfg.catalogMode = CatalogMode.LocalXPSDServer;
      solver.solverCfg.catalog = job.catalog;
      var width = window.mainView.image.width, height = window.mainView.image.height;
      solver.metadata.width = width;
      solver.metadata.height = height;
      solver.solveImage( window );
      if ( !window.hasAstrometricSolution )
         throw new Error( "No solution found" );
      var points = [];
      for ( var i = 0; i <= 6; ++i )
         for ( var j = 0; j <= 6; ++j )
         {
            var p = window.imageToCelestial( width*i/6, height*j/6 );
            points.push( [ width*i/6, height*j/6, p.x, p.y ] );
         }
      return points;
   }
   finally
   {
      for ( var k = 0; k < windows.length; ++k )
         windows[k].forceClose();
   }
}

try
{
   report();
   var gaia = new Gaia;
   gaia.command = "configure";
   gaia.dataRelease = Gaia[job.release];
   gaia.databaseFilePaths = job.files.map( function( f ) { return [ f ]; } );
   if ( job.index )
      gaia.astrometricIndexFilePath = job.index;
   if ( !gaia.executeGlobal() )
      throw new Error( "PixInsight cannot use the Gaia files" );
   for ( var n = 0; n < job.images.length; ++n )
   {
      var result = { id: job.images[n].id };
      try
      {
         result.points = solve( job.images[n] );
      }
      catch ( error )
      {
         result.error = String( error.message || error );
      }
      state.results.push( result );
      state.done = n + 1;
      report();
   }
   state.finished = true;
}
catch ( error )
{
   state.error = String( error.message || error );
}
report();
